"""导出报告可直接引用和复核的摘要表。"""

from pathlib import Path

import pandas as pd


def write_tables(
    output: Path, monthly: pd.DataFrame, contributors: pd.DataFrame, releases: pd.DataFrame
):
    output.mkdir(parents=True, exist_ok=True)
    annual = monthly.groupby(monthly.index.year).sum()
    annual.index.name = "year"
    annual["net_lines"] = annual["lines_added"] - annual["lines_deleted"]
    annual.to_csv(output / "annual_activity.csv")
    contributors.head(10).to_csv(output / "top_contributors.csv", index=False)
    release_summary = releases[["tag", "release_date", "interval_days", "commits"]].astype({
        "interval_days": "Int64", "commits": "Int64",
    })
    release_summary.to_csv(output / "release_windows.csv", index=False, date_format="%Y-%m-%d")
