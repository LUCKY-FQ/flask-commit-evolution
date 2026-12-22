"""一次生成 Flask 提交分类、月度和季度趋势、类型占比与报告汇总表。"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from src.analyze import classify, metrics_common as common


def aggregate(commits: pd.DataFrame, freq: str, start, end):
    """直接对提交分组，避免季度作者重复计数、月占比简单平均。"""
    name = {"M": "month", "Q": "quarter"}[freq]
    periods = pd.period_range(start, end, freq=freq, name=name)
    key = commits["_date"].dt.to_period(freq).rename(name)
    totals = commits.groupby(key).agg(
        commits=("commit_hash", "size"),
        lines_added=("lines_added", "sum"),
        lines_deleted=("lines_deleted", "sum"),
        merge_commits=("is_merge", "sum"),
        active_authors=("author_id", "nunique"),
    ).reindex(periods, fill_value=0)
    active = totals.loc[totals["commits"] > 0, "commits"]
    totals["merge_share"] = (totals["merge_commits"] / active).fillna(0)
    counts = pd.crosstab(key, commits["commit_type"]).reindex(
        index=active.index, columns=classify.TYPES, fill_value=0
    )
    shares = counts.div(active, axis=0)
    # 月用月初日期，便于 D 直接作为时间轴。季度使用 YYYYQn。
    if freq == "M":
        totals.index = totals.index.to_timestamp()
        shares.index = shares.index.to_timestamp()
    return totals.reset_index(), shares.reset_index()


def run(args: argparse.Namespace) -> None:
    commits = classify.classify_commits(args.data_dir, args.repo_dir)
    write_trends(commits, args)


def write_trends(commits: pd.DataFrame, args: argparse.Namespace) -> None:
    """对传入分类结果复用同一时间窗口、分母和输出格式。"""
    start, end = common.load_window_config(args.config)
    start = pd.Timestamp(start) if start else commits["_date"].min()
    end = pd.Timestamp(end) if end else commits["_date"].max()
    commits = commits.loc[commits["_date"].between(start, end)]
    if commits.empty:
        raise ValueError("指定时间范围内没有提交")

    classify.write_typed(commits, args.output_dir)
    metrics = args.output_dir / "metrics"
    for freq, trend_file, share_file in [
        ("M", "monthly_trends.csv", "type_share.csv"),
        ("Q", "quarterly_trends.csv", "quarterly_type_share.csv"),
    ]:
        totals, shares = aggregate(commits, freq, start, end)
        common.write_metrics(totals, metrics / trend_file, list(totals))
        common.write_metrics(shares, metrics / share_file, list(shares))
        print(f"[B] {trend_file} {len(totals)} 期，{share_file} {len(shares)} 个活跃期")

    counts = commits["commit_type"].value_counts().reindex(classify.TYPES, fill_value=0)
    table = counts.rename_axis("commit_type").reset_index(name="commits")
    table["share"] = table["commits"] / len(commits)
    common.write_metrics(table, args.tables_dir / "table_commit_types.csv", list(table))
    print(f"[B] 已分类 {len(commits)} 条，含合并提交 {commits['is_merge'].sum()} 条。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    classify.add_arguments(parser)
    parser.add_argument("--config", type=common.resolve_path, default=common.DEFAULT_CONFIG)
    parser.add_argument("--tables-dir", type=common.resolve_path, default=common.PROJECT_ROOT / "report/tables")
    run(parser.parse_args())
