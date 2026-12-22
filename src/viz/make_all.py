"""从同一批输入一键生成报告图件与汇总表。"""

import argparse
from pathlib import Path

import pandas as pd
import yaml

from src.analyze import metrics_common as common

from . import style
from .make_tables import write_tables
from .plot_contributors import plot_author_distribution, plot_concentration, plot_retention
from .plot_releases import plot_release_cadence
from .plot_trends import plot_monthly, plot_type_share
from .sample_metrics import (
    contributor_metrics, monthly_metrics, read_source, release_metrics, retention_metrics,
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, help="源表目录；单独指定时生成源表预览")
    parser.add_argument("--metrics-dir", type=Path, help="B、C 的同批次指标目录")
    parser.add_argument("--figures-dir", type=Path)
    parser.add_argument("--tables-dir", type=Path)
    parser.add_argument("--config", type=Path, default=Path("config/repos.yaml"))
    parser.add_argument("--font", type=Path, help="指定中文字体文件")
    args = parser.parse_args()

    metrics = args.metrics_dir
    if metrics is None and args.data_dir is None:
        metrics = Path("data/processed/metrics")
    data = args.data_dir or metrics.parent
    if metrics is not None and not (metrics / "monthly_trends.csv").is_file():
        parser.error(f"{metrics} 缺少正式指标。请按 report/figures/README_figures.md 生成 B、C 指标。")
    output = Path("report") if metrics is not None else Path("data/processed/preview")
    figures_dir = args.figures_dir or output / "figures"
    tables_dir = args.tables_dir or output / "tables"

    with args.config.open(encoding="utf-8") as stream:
        cutoff = pd.Timestamp(yaml.safe_load(stream)["data_cutoff"])
    source = data.as_posix()
    if metrics:
        monthly = pd.read_csv(metrics / "monthly_trends.csv", parse_dates=["month"]).set_index("month")
        monthly = monthly[["commits", "lines_added", "lines_deleted"]]
        shares = pd.read_csv(metrics / "type_share.csv", parse_dates=["month"]).set_index("month")
        annual = pd.read_csv(metrics / "bus_factor.csv", dtype={"period": str})
        concentration = annual.loc[annual.period != "all"].set_index("period").rename(columns={
            "top1_share": "top1", "top5_share": "top5", "bus_factor_50": "bus50", "bus_factor_80": "bus80",
        })
        concentration.index = pd.to_datetime(concentration.index, format="%Y")
        totals = pd.read_csv(metrics / "contributors.csv")
        release_windows = pd.read_csv(metrics / "release_metrics.csv", parse_dates=["release_date"])
        start, end = common.load_window_config(args.config)
        bots = common.load_bots_config(common.DEFAULT_BOTS_CONFIG)
        commits, _ = common.filter_commits(common.load_commits(data), start_date=start, cutoff_date=end,
                                            bots_cfg=bots, exclude_merges=bots.get("exclude_merge_commits", True))
        if not commits.groupby("author_id").size().sort_index().equals(
            totals.set_index("author_id")["commits"].sort_index()
        ):
            raise ValueError("贡献者指标与源表的有效提交数不一致，请使用同一批次数据。")
        commits["author_date"] = commits["author_date"].dt.tz_localize(None)
        axis_period = "统计年份（UTC）"
        inputs = [f"{metrics}/monthly_trends.csv、release_metrics.csv", f"{metrics}/type_share.csv",
                  f"{metrics}/bus_factor.csv", f"{metrics}/release_metrics.csv", f"{metrics}/contributors.csv"]
    else:
        commits, releases, authors = read_source(data, cutoff)
        monthly, shares = monthly_metrics(commits, cutoff)
        concentration, totals = contributor_metrics(commits, authors, monthly.index)
        release_windows = release_metrics(commits, releases)
        axis_period = "提交月份（UTC）"
        inputs = [f"{source}/commits.csv、releases.csv", f"{source}/commits.csv",
                  f"{source}/commits.csv", f"{source}/releases.csv、commits.csv", f"{source}/commits.csv、authors.csv"]
    cohorts = retention_metrics(commits, cutoff)
    figures_dir.mkdir(parents=True, exist_ok=True)
    style.configure(args.font)
    plot_monthly(monthly, release_windows, figures_dir, inputs[0])
    plot_type_share(shares, figures_dir, inputs[1])
    plot_concentration(concentration, figures_dir, inputs[2], axis_period)
    plot_release_cadence(release_windows, figures_dir, inputs[3])
    plot_author_distribution(totals, figures_dir, inputs[4])
    plot_retention(cohorts, figures_dir, source)
    write_tables(tables_dir, monthly, totals, release_windows)


if __name__ == "__main__":
    main()
