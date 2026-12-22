"""用数据契约中的源表生成样本预览所需的统计量。"""

from pathlib import Path

import pandas as pd


COMMIT_TYPES = ("feat", "fix", "docs", "test", "refactor", "chore", "ci", "other")
UNCLASSIFIED = "未分类"


def read_source(directory: Path, cutoff: pd.Timestamp):
    commits = pd.read_csv(
        directory / "commits.csv",
        usecols=["author_id", "author_date", "commit_type", "lines_added", "lines_deleted"],
        keep_default_na=False,
    )
    releases = pd.read_csv(
        directory / "releases.csv", usecols=["tag", "release_date"], keep_default_na=False
    )
    authors = pd.read_csv(
        directory / "authors.csv", usecols=["author_id", "canonical_name"], keep_default_na=False
    )
    commits["author_date"] = pd.to_datetime(
        commits["author_date"], utc=True, format="ISO8601"
    ).dt.tz_localize(None)
    releases["release_date"] = pd.to_datetime(releases["release_date"], format="%Y-%m-%d")
    commits = commits.loc[commits["author_date"] < cutoff + pd.Timedelta(days=1)].copy()
    releases = releases.loc[releases["release_date"] <= cutoff].copy()
    commits["commit_type"] = commits["commit_type"].replace("", UNCLASSIFIED)
    unexpected = set(commits["commit_type"]) - {*COMMIT_TYPES, UNCLASSIFIED}
    if unexpected:
        raise ValueError(f"commits.csv 包含不符合数据契约的提交类型：{sorted(unexpected)}")
    if commits.empty:
        raise ValueError("commits.csv 在数据截止日前没有可绘制的提交。")
    commits["month"] = commits["author_date"].dt.to_period("M").dt.to_timestamp()
    return commits, releases, authors


def monthly_metrics(commits: pd.DataFrame, cutoff: pd.Timestamp):
    months = pd.date_range(commits["month"].min(), cutoff, freq="MS", name="month")
    monthly = commits.groupby("month").agg(
        commits=("author_id", "size"),
        lines_added=("lines_added", "sum"),
        lines_deleted=("lines_deleted", "sum"),
    ).reindex(months, fill_value=0)
    types = pd.crosstab(commits["month"], commits["commit_type"]).reindex(
        index=months, columns=[*COMMIT_TYPES, UNCLASSIFIED], fill_value=0
    )
    shares = types.div(monthly["commits"].where(monthly["commits"] > 0), axis=0)
    return monthly, shares


def contributor_metrics(commits: pd.DataFrame, authors: pd.DataFrame, months: pd.Index):
    monthly_counts = commits.groupby(["month", "author_id"]).size()
    rows = []
    for month, counts in monthly_counts.groupby(level="month"):
        counts = counts.sort_values(ascending=False)
        total = int(counts.sum())
        cumulative = counts.cumsum()
        rows.append({
            "month": month,
            "top1": counts.iloc[0] / total,
            "top5": counts.head(5).sum() / total,
            "bus50": int((2 * cumulative < total).sum() + 1),
            "bus80": int((5 * cumulative < 4 * total).sum() + 1),
        })
    concentration = pd.DataFrame(rows).set_index("month").reindex(months)
    totals = (
        commits.groupby("author_id").size().rename("commits").reset_index()
        .merge(authors, on="author_id", how="left", validate="one_to_one")
        .sort_values(["commits", "author_id"], ascending=[False, True], ignore_index=True)
    )
    totals["canonical_name"] = totals["canonical_name"].fillna(totals["author_id"])
    return concentration, totals


def retention_metrics(commits: pd.DataFrame, cutoff: pd.Timestamp):
    # 按事件排序后取前两次观测，保留时间戳相同的两次独立提交。
    first_two = commits.sort_values("author_date").groupby("author_id").head(2).copy()
    first_two["event"] = first_two.groupby("author_id").cumcount()
    dates = first_two.pivot(index="author_id", columns="event", values="author_date")
    first = dates[0]
    second = dates.reindex(columns=[1])[1]
    follow_up_end = first + pd.DateOffset(months=12)
    eligible = follow_up_end.dt.normalize() <= cutoff
    retained = second.notna() & (second <= follow_up_end)
    cohorts = pd.DataFrame({
        "cohort": first.dt.year,
        "eligible": eligible,
        "retained": eligible & retained,
    }).groupby("cohort").sum()
    cohorts["retention"] = cohorts["retained"].div(cohorts["eligible"].where(cohorts["eligible"] > 0))
    return cohorts


def release_metrics(commits: pd.DataFrame, releases: pd.DataFrame):
    releases = releases.sort_values(["release_date", "tag"], ignore_index=True).copy()
    commit_days = commits["author_date"].dt.normalize().sort_values()
    through_release = commit_days.searchsorted(releases["release_date"], side="right")
    releases["interval_days"] = releases["release_date"].diff().dt.days
    releases["commits"] = pd.Series(through_release, index=releases.index).diff()
    return releases
