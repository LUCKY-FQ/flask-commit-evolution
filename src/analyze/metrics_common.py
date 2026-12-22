"""贡献者结构与发布节奏分析的公共工具（C 模块）。

负责读取数据契约源表、按配置过滤提交与机器人、校验作者外键，
以及以统一格式写出指标 CSV。字段与口径说明见
``docs/contributors_releases_metrics.md``。
"""
from __future__ import annotations

import argparse
import re
from datetime import date
from pathlib import Path

import pandas as pd
import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = PROJECT_ROOT / "config" / "repos.yaml"
DEFAULT_BOTS_CONFIG = PROJECT_ROOT / "config" / "bots.yaml"
DEFAULT_DATA_DIR = PROJECT_ROOT / "data" / "processed"
DEFAULT_OUT_DIR = DEFAULT_DATA_DIR / "metrics"

COMMIT_REQUIRED_COLUMNS = [
    "repo",
    "commit_hash",
    "author_name",
    "author_email",
    "author_id",
    "author_date",
    "lines_added",
    "lines_deleted",
    "is_merge",
]
AUTHOR_REQUIRED_COLUMNS = ["author_id", "canonical_name"]
RELEASE_REQUIRED_COLUMNS = ["repo", "tag", "release_date", "commit_hash"]


def resolve_path(path: str | Path) -> Path:
    """相对路径默认相对项目根目录解析，与采集模块保持一致。"""
    p = Path(path)
    if p.is_absolute():
        return p
    return PROJECT_ROOT / p


def load_yaml(path: str | Path) -> dict:
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"配置文件不存在：{path}")
    with path.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    return data or {}


def parse_date(value: object | None) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value).strip())


def load_window_config(path: str | Path) -> tuple[date | None, date | None]:
    """返回 repos.yaml 中的 (start_date, data_cutoff)。"""
    cfg = load_yaml(path)
    return parse_date(cfg.get("start_date")), parse_date(cfg.get("data_cutoff"))


def load_bots_config(path: str | Path) -> dict:
    """读取 bots.yaml；文件不存在时返回空规则。"""
    path = Path(path)
    if not path.exists():
        return {"bot_patterns": [], "bot_keywords": [], "exclude_merge_commits": True}
    cfg = load_yaml(path)
    cfg.setdefault("bot_patterns", [])
    cfg.setdefault("bot_keywords", [])
    cfg.setdefault("exclude_merge_commits", True)
    return cfg


def read_csv_rows(path: str | Path) -> pd.DataFrame:
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"输入数据文件不存在：{path}")
    return pd.read_csv(path, dtype=str, keep_default_na=False)


def require_columns(df: pd.DataFrame, columns: list[str], source: str) -> None:
    missing = [col for col in columns if col not in df.columns]
    if missing:
        raise ValueError(f"{source} 缺少数据契约字段：{', '.join(missing)}")


def _parse_bool_series(series: pd.Series) -> pd.Series:
    values = series.astype(str).str.strip().str.lower()
    return values.isin({"true", "1", "yes", "y"})


def load_commits(data_dir: str | Path) -> pd.DataFrame:
    """读取 commits.csv，标准化时间、数值与布尔字段，并附加 UTC 日期列 ``_date``。"""
    path = Path(data_dir) / "commits.csv"
    commits = read_csv_rows(path)
    require_columns(commits, COMMIT_REQUIRED_COLUMNS, str(path))
    for col in ("repo", "commit_hash", "author_name", "author_email", "author_id"):
        commits[col] = commits[col].astype(str).str.strip()
    commits["author_date"] = pd.to_datetime(
        commits["author_date"].astype(str).str.strip(), utc=True, format="ISO8601"
    )
    for col in ("lines_added", "lines_deleted"):
        commits[col] = pd.to_numeric(
            commits[col].astype(str).str.strip().replace("", "0"), errors="raise"
        ).astype("int64")
    commits["is_merge"] = _parse_bool_series(commits["is_merge"])
    commits["_date"] = commits["author_date"].dt.tz_convert("UTC").dt.tz_localize(None).dt.normalize()
    return commits


def load_authors(data_dir: str | Path) -> pd.DataFrame:
    """读取 authors.csv 并检查 author_id 非空且唯一。"""
    path = Path(data_dir) / "authors.csv"
    authors = read_csv_rows(path)
    require_columns(authors, AUTHOR_REQUIRED_COLUMNS, str(path))
    authors["author_id"] = authors["author_id"].astype(str).str.strip()
    authors["canonical_name"] = authors["canonical_name"].astype(str).str.strip()
    if authors["author_id"].eq("").any():
        raise ValueError(f"{path} 存在空 author_id")
    dup = authors["author_id"][authors["author_id"].duplicated()].tolist()
    if dup:
        raise ValueError(f"{path} 存在重复 author_id：{', '.join(sorted(set(dup))[:5])}")
    return authors


def authors_name_map(authors: pd.DataFrame) -> dict[str, str]:
    return {
        author_id: (name or author_id)
        for author_id, name in zip(authors["author_id"], authors["canonical_name"])
    }


def bot_mask(commits: pd.DataFrame, bots_cfg: dict) -> pd.Series:
    """按 bot_patterns / bot_keywords 对作者名与邮箱做不区分大小写的包含匹配。"""
    tokens = [
        str(token).strip().lower()
        for key in ("bot_patterns", "bot_keywords")
        for token in (bots_cfg.get(key) or [])
        if str(token).strip()
    ]
    if not tokens or commits.empty:
        return pd.Series(False, index=commits.index)
    names = commits["author_name"].astype(str).str.lower()
    emails = commits["author_email"].astype(str).str.lower()
    mask = pd.Series(False, index=commits.index)
    for token in tokens:
        pattern = re.escape(token)
        mask |= names.str.contains(pattern, regex=True) | emails.str.contains(pattern, regex=True)
    return mask


def filter_commits(
    commits: pd.DataFrame,
    *,
    start_date: date | None,
    cutoff_date: date | None,
    bots_cfg: dict,
    exclude_merges: bool = True,
    exclude_bots: bool = True,
) -> tuple[pd.DataFrame, dict[str, int]]:
    """按截止日/起始日、合并提交与机器人规则过滤，并返回每一步的剔除计数。"""
    stats = {
        "raw": len(commits),
        "cutoff_excluded": 0,
        "start_excluded": 0,
        "merge_excluded": 0,
        "bot_excluded": 0,
        "included": 0,
    }
    df = commits.copy()
    if cutoff_date is not None:
        mask = df["_date"] <= pd.Timestamp(cutoff_date)
        stats["cutoff_excluded"] = int((~mask).sum())
        df = df.loc[mask]
    if start_date is not None:
        mask = df["_date"] >= pd.Timestamp(start_date)
        stats["start_excluded"] = int((~mask).sum())
        df = df.loc[mask]
    if exclude_merges:
        mask = ~df["is_merge"]
        stats["merge_excluded"] = int((~mask).sum())
        df = df.loc[mask]
    if exclude_bots:
        mask = ~bot_mask(df, bots_cfg)
        stats["bot_excluded"] = int((~mask).sum())
        df = df.loc[mask]
    stats["included"] = len(df)
    return df.reset_index(drop=True), stats


def validate_commits_against_authors(commits: pd.DataFrame, authors: pd.DataFrame) -> None:
    """确保参与统计的每条提交 author_id 都能在 authors.csv 中找到。"""
    if commits.empty:
        return
    known = set(authors["author_id"])
    unknown = commits.loc[~commits["author_id"].isin(known), ["commit_hash", "author_id"]]
    if not unknown.empty:
        examples = "; ".join(
            f"{row.commit_hash}({row.author_id or '空'})" for row in unknown.head(5).itertuples()
        )
        raise ValueError(
            f"commits.csv 中有 {len(unknown)} 条提交的 author_id 不在 authors.csv 中，"
            f"违反作者外键对齐要求。示例：{examples}"
        )


def nullable_int(series: pd.Series) -> pd.Series:
    """转换为可含空值的 Int64 列，避免整数值被写成浮点格式。"""
    values = [None if pd.isna(value) else int(value) for value in series]
    return pd.Series(pd.array(values, dtype="Int64"), index=series.index)


def format_utc(series: pd.Series) -> pd.Series:
    """把 UTC 时间列格式化为与数据契约一致的 ISO 8601 秒级字符串。"""
    return series.dt.tz_convert("UTC").dt.strftime("%Y-%m-%dT%H:%M:%S+00:00")


def write_metrics(df: pd.DataFrame, path: str | Path, columns: list[str]) -> int:
    """按固定列顺序写出 UTF-8 CSV，浮点保留 6 位小数，缺失值写空。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    output = df.reindex(columns=columns)
    output.to_csv(
        path,
        index=False,
        encoding="utf-8",
        lineterminator="\n",
        float_format="%.6f",
        na_rep="",
    )
    return len(output)


def add_common_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--data-dir", default=str(DEFAULT_DATA_DIR), help="数据契约源表目录（默认 data/processed）"
    )
    parser.add_argument(
        "--out-dir", default=str(DEFAULT_OUT_DIR), help="指标输出目录（默认 data/processed/metrics）"
    )
    parser.add_argument("--config", default=str(DEFAULT_CONFIG), help="repos.yaml 路径")
    parser.add_argument("--bots-config", default=str(DEFAULT_BOTS_CONFIG), help="bots.yaml 路径")
    parser.add_argument(
        "--include-merges", action="store_true", help="保留合并提交（默认按 bots.yaml 剔除）"
    )
    parser.add_argument(
        "--include-bots", action="store_true", help="保留机器人账号（默认按 bots.yaml 剔除）"
    )


def resolve_run_options(args: argparse.Namespace) -> dict:
    data_dir = resolve_path(args.data_dir)
    out_dir = resolve_path(args.out_dir)
    start_date, cutoff_date = load_window_config(resolve_path(args.config))
    bots_cfg = load_bots_config(resolve_path(args.bots_config))
    configured_exclude_merges = bool(bots_cfg.get("exclude_merge_commits", True))
    return {
        "data_dir": data_dir,
        "out_dir": out_dir,
        "start_date": start_date,
        "cutoff_date": cutoff_date,
        "bots_cfg": bots_cfg,
        "exclude_merges": configured_exclude_merges and not args.include_merges,
        "exclude_bots": not args.include_bots,
    }


def format_filter_stats(stats: dict[str, int]) -> str:
    return (
        f"原始={stats['raw']}，扣除截止日外={stats['cutoff_excluded']}，"
        f"起始日前={stats['start_excluded']}，合并提交={stats['merge_excluded']}，"
        f"机器人={stats['bot_excluded']}，参与统计={stats['included']}"
    )
