"""贡献者结构与 bus factor 指标（C 模块）。

输出（默认写到 ``data/processed/metrics/``）：
- ``contributors.csv``：全周期按作者的提交数、增删行、占比、首末提交、核心贡献者标记；
- ``contributors_yearly.csv``：按年度拆分的同一组作者指标；
- ``bus_factor.csv``：全周期与年度 Top1/Top5/Top10 占比及 50%/80% 覆盖率 bus factor。

口径与过滤规则见 ``docs/contributors_releases_metrics.md``。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from metrics_common import (
        add_common_args,
        authors_name_map,
        filter_commits,
        format_filter_stats,
        format_utc,
        load_authors,
        load_commits,
        resolve_run_options,
        validate_commits_against_authors,
        write_metrics,
    )
else:
    from .metrics_common import (
        add_common_args,
        authors_name_map,
        filter_commits,
        format_filter_stats,
        format_utc,
        load_authors,
        load_commits,
        resolve_run_options,
        validate_commits_against_authors,
        write_metrics,
    )

CONTRIBUTOR_FIELDS = [
    "author_id",
    "canonical_name",
    "commits",
    "share",
    "lines_added",
    "lines_deleted",
    "first_commit",
    "last_commit",
    "is_core",
]
YEARLY_FIELDS = ["year"] + CONTRIBUTOR_FIELDS
BUS_FACTOR_FIELDS = [
    "period",
    "commits",
    "authors",
    "top1_share",
    "top5_share",
    "top10_share",
    "bus_factor_50",
    "bus_factor_80",
]

CORE_COVERAGE_NUMERATOR = 4
CORE_COVERAGE_DENOMINATOR = 5  # 覆盖 80% 提交
BUS_FACTOR_DEFINITIONS = {"50": (1, 2), "80": (4, 5)}


def _bus_factor(counts: list[int], numerator: int, denominator: int) -> int:
    """覆盖指定比例提交所需的最少作者数；counts 按提交数降序排列。"""
    total = sum(counts)
    if total <= 0:
        return 0
    cumulative = 0
    for index, count in enumerate(counts, start=1):
        cumulative += count
        if cumulative * denominator >= total * numerator:
            return index
    return len(counts)


def _top_share(counts: list[int], top_n: int) -> float:
    total = sum(counts)
    if total <= 0:
        return 0.0
    return sum(counts[:top_n]) / total


def _summarize_period(commits, authors_map: dict[str, str]) -> "pd.DataFrame":
    import pandas as pd

    grouped = (
        commits.groupby("author_id", as_index=False, sort=False)
        .agg(
            commits=("author_id", "size"),
            lines_added=("lines_added", "sum"),
            lines_deleted=("lines_deleted", "sum"),
            first_commit=("author_date", "min"),
            last_commit=("author_date", "max"),
        )
    )
    total = int(grouped["commits"].sum())
    grouped["canonical_name"] = (
        grouped["author_id"].map(authors_map).fillna(grouped["author_id"])
    )
    grouped["share"] = grouped["commits"] / total if total else 0.0
    grouped["first_commit"] = format_utc(grouped["first_commit"])
    grouped["last_commit"] = format_utc(grouped["last_commit"])
    grouped = grouped.sort_values(
        ["commits", "lines_added", "lines_deleted", "author_id"],
        ascending=[False, False, False, True],
        kind="mergesort",
    ).reset_index(drop=True)

    is_core = []
    cumulative = 0
    for count in grouped["commits"]:
        is_core.append(cumulative * CORE_COVERAGE_DENOMINATOR < total * CORE_COVERAGE_NUMERATOR)
        cumulative += int(count)
    grouped["is_core"] = is_core
    grouped["commits"] = grouped["commits"].astype("int64")
    grouped["lines_added"] = grouped["lines_added"].astype("int64")
    grouped["lines_deleted"] = grouped["lines_deleted"].astype("int64")
    grouped["share"] = grouped["share"].astype("float64")
    return grouped


def _bus_factor_row(period: str, counts: list[int]) -> dict:
    total = sum(counts)
    return {
        "period": period,
        "commits": total,
        "authors": len(counts),
        "top1_share": _top_share(counts, 1),
        "top5_share": _top_share(counts, 5),
        "top10_share": _top_share(counts, 10),
        "bus_factor_50": _bus_factor(counts, *BUS_FACTOR_DEFINITIONS["50"]),
        "bus_factor_80": _bus_factor(counts, *BUS_FACTOR_DEFINITIONS["80"]),
    }


def build_metrics(commits, authors_map: dict[str, str]) -> tuple:
    """由已过滤提交构建 (contributors, contributors_yearly, bus_factor) 三个表。"""
    import pandas as pd

    if commits.empty:
        contributors = pd.DataFrame(columns=CONTRIBUTOR_FIELDS)
        yearly = pd.DataFrame(columns=YEARLY_FIELDS)
        bus = pd.DataFrame(columns=BUS_FACTOR_FIELDS)
        return contributors, yearly, bus

    contributors = _summarize_period(commits, authors_map)
    contributors = contributors.reindex(columns=CONTRIBUTOR_FIELDS)

    with_year = commits.assign(year=commits["author_date"].dt.year)
    yearly_frames = []
    bus_rows = []
    all_counts = (
        commits.groupby("author_id").size().sort_values(ascending=False).astype(int).tolist()
    )
    bus_rows.append(_bus_factor_row("all", all_counts))
    for year, group in with_year.groupby("year", sort=True):
        summary = _summarize_period(group, authors_map)
        summary.insert(0, "year", int(year))
        yearly_frames.append(summary.reindex(columns=YEARLY_FIELDS))
        counts = (
            group.groupby("author_id")
            .size()
            .sort_values(ascending=False)
            .astype(int)
            .tolist()
        )
        bus_rows.append(_bus_factor_row(str(int(year)), counts))

    yearly = (
        pd.concat(yearly_frames, ignore_index=True)
        if yearly_frames
        else pd.DataFrame(columns=YEARLY_FIELDS)
    )
    yearly["year"] = yearly["year"].astype("int64")
    bus = pd.DataFrame(bus_rows, columns=BUS_FACTOR_FIELDS)
    for col in ("commits", "authors", "bus_factor_50", "bus_factor_80"):
        bus[col] = bus[col].astype("int64")
    for col in ("top1_share", "top5_share", "top10_share"):
        bus[col] = bus[col].astype("float64")
    return contributors, yearly, bus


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
    log(f"[contributors] 过滤：{format_filter_stats(stats)}")

    contributors, yearly, bus = build_metrics(commits, authors_name_map(authors))
    counts = {
        "contributors": write_metrics(contributors, out_dir / "contributors.csv", CONTRIBUTOR_FIELDS),
        "contributors_yearly": write_metrics(
            yearly, out_dir / "contributors_yearly.csv", YEARLY_FIELDS
        ),
        "bus_factor": write_metrics(bus, out_dir / "bus_factor.csv", BUS_FACTOR_FIELDS),
    }
    log(f"[contributors] 已写出：{counts} -> {out_dir}")
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="生成贡献者结构与 bus factor 指标 CSV")
    add_common_args(parser)
    args = parser.parse_args(argv)
    options = resolve_run_options(args)
    run(log=print, **options)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
