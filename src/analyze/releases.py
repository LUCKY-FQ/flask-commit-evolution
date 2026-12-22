"""发布节奏指标（C 模块）。

输出（默认写到 ``data/processed/metrics/``）：
- ``release_metrics.csv``：按发布日期升序的每个版本 tag 的间隔、窗口提交/作者/增删行、
  发布前窗口与发布后窗口的日均提交速率、数据质量标记；
- ``release_anomalies.csv``：被标记的异常 tag 明细（缺失/非法日期、重复 tag、同日多版本、
  长间隔、版本号回退、共享 commit、维护分支标签、预发布标签等），不静默丢弃。

口径与过滤规则见 ``docs/contributors_releases_metrics.md``。
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from metrics_common import (
        RELEASE_REQUIRED_COLUMNS,
        add_common_args,
        filter_commits,
        format_filter_stats,
        load_authors,
        load_commits,
        nullable_int,
        read_csv_rows,
        require_columns,
        resolve_run_options,
        validate_commits_against_authors,
        write_metrics,
    )
else:
    from .metrics_common import (
        RELEASE_REQUIRED_COLUMNS,
        add_common_args,
        filter_commits,
        format_filter_stats,
        load_authors,
        load_commits,
        nullable_int,
        read_csv_rows,
        require_columns,
        resolve_run_options,
        validate_commits_against_authors,
        write_metrics,
    )

RELEASE_METRIC_FIELDS = [
    "repo",
    "tag",
    "release_date",
    "commit_hash",
    "interval_days",
    "commits",
    "authors",
    "lines_added",
    "lines_deleted",
    "commits_per_day_before",
    "next_interval_days",
    "next_commits",
    "commits_per_day_after",
    "quality_flags",
]
ANOMALY_FIELDS = ["repo", "tag", "release_date", "commit_hash", "flag", "detail"]

LONG_INTERVAL_DAYS = 365
SERIES_TAG_RE = re.compile(r"\.x$", flags=re.IGNORECASE)
PRERELEASE_RE = re.compile(r"(?:rc|alpha|beta|dev|a|b)\d*$", flags=re.IGNORECASE)
VERSION_PREFIX_RE = re.compile(r"^(\d+(?:\.\d+)*)")


def _version_key(tag: str) -> tuple[int, ...] | None:
    if SERIES_TAG_RE.search(tag):
        return None
    match = VERSION_PREFIX_RE.match(tag)
    if not match:
        return None
    return tuple(int(part) for part in match.group(1).split("."))


def load_releases(data_dir: Path):
    """读取 releases.csv，保留原始日期字符串并解析 UTC 日期（非法日期为 NaT）。"""
    import pandas as pd

    path = data_dir / "releases.csv"
    releases = read_csv_rows(path)
    require_columns(releases, RELEASE_REQUIRED_COLUMNS, str(path))
    for col in ("repo", "tag", "commit_hash"):
        releases[col] = releases[col].astype(str).str.strip()
    raw_dates = releases["release_date"].astype(str).str.strip()
    releases["_raw_release_date"] = raw_dates
    releases["_release_date"] = pd.to_datetime(raw_dates, format="%Y-%m-%d", errors="coerce")
    return releases


def _window_stats(commits, lo_date, hi_date) -> tuple[int, int, int, int]:
    mask = (commits["_date"] > lo_date) & (commits["_date"] <= hi_date)
    subset = commits.loc[mask]
    return (
        int(len(subset)),
        int(subset["author_id"].nunique()) if len(subset) else 0,
        int(subset["lines_added"].sum()) if len(subset) else 0,
        int(subset["lines_deleted"].sum()) if len(subset) else 0,
    )


def _rate(commits_count: int | None, interval_days: int | None) -> float | None:
    if commits_count is None or interval_days is None or interval_days <= 0:
        return None
    return commits_count / interval_days


def build_metrics(commits, releases, start_date=None, cutoff_date=None, log=print):
    """构建 release_metrics 与 release_anomalies 两个表。"""
    import pandas as pd

    anomalies: list[dict] = []
    valid_frames: list[pd.DataFrame] = []

    def add_anomaly(row, flag: str, detail: str = "") -> None:
        anomalies.append(
            {
                "repo": row.get("repo", ""),
                "tag": row.get("tag", ""),
                "release_date": row.get("_raw_release_date", ""),
                "commit_hash": row.get("commit_hash", ""),
                "flag": flag,
                "detail": detail,
            }
        )

    work = releases.copy()

    # 1) 重复 tag：保留最后一条，并记录被忽略的较早条目
    duplicated = work.duplicated(subset=["repo", "tag"], keep="last")
    for _, row in work.loc[duplicated].iterrows():
        add_anomaly(row, "duplicate_tag", f"重复 tag，保留最后一次出现的记录；重复行日期={row['_raw_release_date']}")
    work = work.loc[~duplicated].copy()

    # 2) 缺失/非法日期：不进入区间指标，但写入异常明细
    invalid_mask = work["_release_date"].isna()
    for _, row in work.loc[invalid_mask].iterrows():
        raw = str(row["_raw_release_date"])
        flag = "missing_release_date" if raw == "" else "invalid_release_date"
        add_anomaly(row, flag, f"原始 release_date={raw!r}，无法放入时间轴，已从 release_metrics 排除")
    work = work.loc[~invalid_mask].copy()

    # 3) 截止日与起始日之外：按数据窗口排除（仅日志记录，不属于 tag 异常）
    if cutoff_date is not None:
        mask = work["_release_date"] <= pd.Timestamp(cutoff_date)
        if int((~mask).sum()):
            log(f"[releases] 截止日 {cutoff_date} 之后排除 {int((~mask).sum())} 个 tag")
        work = work.loc[mask].copy()
    if start_date is not None:
        mask = work["_release_date"] >= pd.Timestamp(start_date)
        if int((~mask).sum()):
            log(f"[releases] 起始日 {start_date} 之前排除 {int((~mask).sum())} 个 tag")
        work = work.loc[mask].copy()

    input_order_unsorted: list[tuple[str, int]] = []
    for repo, repo_releases in work.groupby("repo", sort=True):
        original_order = repo_releases.index.tolist()
        sorted_releases = repo_releases.sort_values(
            ["_release_date", "tag"], kind="mergesort"
        )
        if original_order != sorted_releases.index.tolist():
            input_order_unsorted.append((repo, len(repo_releases)))
        repo_releases = sorted_releases.reset_index(drop=True)
        repo_commits = commits.loc[commits["repo"] == repo].reset_index(drop=True)
        if repo_commits.empty:
            log(f"[releases] {repo} 没有可用于窗口统计的提交，窗口计数按 0 记录")

        commit_groups = repo_releases.loc[repo_releases["commit_hash"] != ""].groupby("commit_hash")
        shared_map: dict[str, list[str]] = {
            commit_hash: tags["tag"].tolist()
            for commit_hash, tags in commit_groups
            if len(tags) > 1
        }
        same_date_counts = repo_releases["_release_date"].value_counts()

        last_version_key: tuple[int, ...] | None = None
        records: list[dict] = []
        for idx, row in repo_releases.iterrows():
            tag = row["tag"]
            release_date = row["_release_date"]
            flags: list[str] = []
            details: list[str] = []

            interval_days: int | None = None
            commits_count = authors_count = lines_added = lines_deleted = None
            next_interval_days = next_commits = None

            if idx > 0:
                prev_row = repo_releases.iloc[idx - 1]
                prev_date = prev_row["_release_date"]
                interval_days = int((release_date - prev_date).days)
                commits_count, authors_count, lines_added, lines_deleted = _window_stats(
                    repo_commits, prev_date, release_date
                )
            if idx + 1 < len(repo_releases):
                next_row = repo_releases.iloc[idx + 1]
                next_date = next_row["_release_date"]
                next_interval_days = int((next_date - release_date).days)
                next_commits, _, _, _ = _window_stats(repo_commits, release_date, next_date)

            series_tag = bool(SERIES_TAG_RE.search(tag))
            if series_tag:
                flags.append("series_tag")
                details.append("维护分支系列标签（*.x）")
            if PRERELEASE_RE.search(tag):
                flags.append("prerelease_tag")
                details.append("预发布/候选版本标签")
            if same_date_counts.get(release_date, 0) > 1:
                flags.append("same_day_release")
                same_tags = repo_releases.loc[
                    repo_releases["_release_date"] == release_date, "tag"
                ].tolist()
                details.append(f"同日标签={','.join(same_tags)}")
            if interval_days is not None and interval_days > LONG_INTERVAL_DAYS:
                flags.append("long_interval")
                details.append(f"interval_days={interval_days} > {LONG_INTERVAL_DAYS}")

            version_key = _version_key(tag)
            if version_key is not None:
                if last_version_key is not None and version_key < last_version_key:
                    flags.append("version_order_decrease")
                    details.append(
                        f"版本序号 {'.'.join(map(str, version_key))} < 前一版本 "
                        f"{'.'.join(map(str, last_version_key))}"
                    )
                last_version_key = version_key

            if row["commit_hash"] == "":
                flags.append("missing_commit_hash")
                details.append("commit_hash 为空")
            elif row["commit_hash"] in shared_map:
                tags = shared_map[row["commit_hash"]]
                flags.append("shared_commit_hash")
                details.append(f"同一 commit 指向多个 tag={','.join(tags)}")

            quality_flags = ";".join(flags)
            for flag, detail in zip(flags, details):
                add_anomaly(row, flag, detail)

            records.append(
                {
                    "repo": repo,
                    "tag": tag,
                    "release_date": release_date.strftime("%Y-%m-%d"),
                    "commit_hash": row["commit_hash"],
                    "interval_days": interval_days,
                    "commits": commits_count,
                    "authors": authors_count,
                    "lines_added": lines_added,
                    "lines_deleted": lines_deleted,
                    "commits_per_day_before": _rate(commits_count, interval_days),
                    "next_interval_days": next_interval_days,
                    "next_commits": next_commits,
                    "commits_per_day_after": _rate(next_commits, next_interval_days),
                    "quality_flags": quality_flags,
                }
            )

        valid_frames.append(pd.DataFrame(records, columns=RELEASE_METRIC_FIELDS))

    # 检查输入顺序是否原本有序（记录而非静默重排）
    for repo, count in input_order_unsorted:
        log(f"[releases] {repo} 输入 tag 未按发布日期升序，已按 (release_date, tag) 排序")
        anomalies.append(
            {
                "repo": repo,
                "tag": "",
                "release_date": "",
                "commit_hash": "",
                "flag": "input_order_unsorted",
                "detail": f"输入 {count} 个 tag 的顺序与 (release_date, tag) 升序不一致，已重排后统计",
            }
        )

    if valid_frames:
        metrics = pd.concat(valid_frames, ignore_index=True)
    else:
        metrics = pd.DataFrame(columns=RELEASE_METRIC_FIELDS)
    for col in (
        "interval_days",
        "commits",
        "authors",
        "lines_added",
        "lines_deleted",
        "next_interval_days",
        "next_commits",
    ):
        metrics[col] = nullable_int(metrics[col])
    for col in ("commits_per_day_before", "commits_per_day_after"):
        metrics[col] = pd.to_numeric(metrics[col], errors="coerce").astype("float64")
    anomalies_df = pd.DataFrame(anomalies, columns=ANOMALY_FIELDS)
    return metrics, anomalies_df


def run(
    data_dir: Path,
    out_dir: Path,
    start_date,
    cutoff_date,
    bots_cfg: dict,
    exclude_merges: bool,
    exclude_bots: bool,
    log=print,
) -> dict[str, int]:
    commits = load_commits(data_dir)
    authors = load_authors(data_dir)
    commits, stats = filter_commits(
        commits,
        start_date=start_date,
        cutoff_date=cutoff_date,
        bots_cfg=bots_cfg,
        exclude_merges=exclude_merges,
        exclude_bots=exclude_bots,
    )
    validate_commits_against_authors(commits, authors)
    log(f"[releases] 过滤：{format_filter_stats(stats)}")

    releases = load_releases(data_dir)
    metrics, anomalies = build_metrics(
        commits, releases, start_date=start_date, cutoff_date=cutoff_date, log=log
    )
    counts = {
        "release_metrics": write_metrics(
            metrics, out_dir / "release_metrics.csv", RELEASE_METRIC_FIELDS
        ),
        "release_anomalies": write_metrics(
            anomalies, out_dir / "release_anomalies.csv", ANOMALY_FIELDS
        ),
    }
    flag_counts = anomalies["flag"].value_counts().to_dict() if len(anomalies) else {}
    log(f"[releases] 异常标记：{flag_counts}")
    log(f"[releases] 已写出：{counts} -> {out_dir}")
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="生成发布节奏指标 CSV")
    add_common_args(parser)
    args = parser.parse_args(argv)
    options = resolve_run_options(args)
    run(log=print, **options)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
