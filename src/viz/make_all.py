"""从同一批输入一键生成报告图件与汇总表。"""

import argparse
from pathlib import Path

import pandas as pd
import yaml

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
    parser.add_argument("--data-dir", type=Path, default=Path("data/sample"), help="数据契约源表目录")
    parser.add_argument("--figures-dir", type=Path, default=Path("report/figures"))
    parser.add_argument("--tables-dir", type=Path, default=Path("report/tables"))
    parser.add_argument("--config", type=Path, default=Path("config/repos.yaml"))
    parser.add_argument("--font", type=Path, help="指定中文字体文件")
    args = parser.parse_args()

    with args.config.open(encoding="utf-8") as stream:
        cutoff = pd.Timestamp(yaml.safe_load(stream)["data_cutoff"])
    commits, releases, authors = read_source(args.data_dir, cutoff)
    monthly, shares = monthly_metrics(commits, cutoff)
    concentration, totals = contributor_metrics(commits, authors, monthly.index)
    cohorts = retention_metrics(commits, cutoff)
    release_windows = release_metrics(commits, releases)

    args.figures_dir.mkdir(parents=True, exist_ok=True)
    style.configure(args.font)
    source = args.data_dir.as_posix()
    plot_monthly(monthly, releases, args.figures_dir, source)
    plot_type_share(shares, args.figures_dir, source)
    plot_concentration(concentration, args.figures_dir, source)
    plot_release_cadence(release_windows, args.figures_dir, source)
    plot_author_distribution(totals, args.figures_dir, source)
    plot_retention(cohorts, args.figures_dir, source)
    write_tables(args.tables_dir, monthly, totals, release_windows)


if __name__ == "__main__":
    main()
