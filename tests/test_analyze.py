"""Member E: classification, trends, contributors and release-cadence tests."""
from __future__ import annotations

from types import SimpleNamespace

import pandas as pd
import pytest

from src.analyze import classify
from src.analyze import contributors as contributor_metrics
from src.analyze import metrics_common as common
from src.analyze import releases as release_metrics
from src.analyze.trends import aggregate


def _change(path: str, *, test: bool = False, doc: bool = False):
    return SimpleNamespace(file_path=path, is_test_file=test, is_doc_file=doc)


def test_classification_boundaries_for_empty_merge_prefix_and_bots():
    assert classify.classify("", {"source"}, False) == "other"
    assert classify.classify("", set(), False) == "other"
    # A single non-source file category is stronger than an empty subject.
    assert classify.classify("", {"docs"}, False) == "docs"
    # Merge commits are always other, even with a conventional-commit prefix.
    assert classify.classify("feat: add something", {"source"}, True) == "other"
    assert classify.classify("Merge pull request #1", {"source"}, True) == "other"

    expected = {
        "feat(cli): add command": "feat",
        "fix(parser)!: correct edge case": "fix",
        "docs: describe the API": "docs",
        "test: cover a boundary": "test",
        "refactor: simplify a helper": "refactor",
        "chore: bump the tool version": "chore",
        "ci: update workflows": "ci",
    }
    for subject, label in expected.items():
        assert classify.classify(subject, {"source"}, False) == label, subject

    # Explicit prefixes win; unknown prefixes fall through to the keyword rules.
    assert classify.classify("perf: speed up parsing", {"source"}, False) == "other"
    assert classify.classify("fix: correct parser", {"docs"}, False) == "docs"
    assert classify.classify("Do not allow invalid input", {"source"}, False) == "fix"
    assert classify.classify("Add support and fix a bug", {"source"}, False) == "fix"
    assert classify.classify("Add a command", {"source"}, False) == "feat"
    assert classify.classify("Update docs typo", {"source"}, False) == "docs"
    assert classify.classify("Add tests for parser", {"source"}, False) == "test"


def test_file_kind_priority_including_bots():
    assert classify.file_kind(_change(".github/workflows/ci.yml")) == "ci"
    assert classify.file_kind(_change(".travis.yml")) == "ci"
    # A .txt requirements file is marked as docs by the generic table rule,
    # but dependency manifests must be classified as chore first.
    assert classify.file_kind(_change("requirements/dev.txt", doc=True)) == "chore"
    assert classify.file_kind(_change("tests/test_app.py", test=True)) == "test"
    assert classify.file_kind(_change("docs/guide.md", doc=True)) == "docs"
    assert classify.file_kind(_change("src/app.py")) == "source"


def test_bot_and_empty_subject_are_classified_by_the_same_rules(
    fixture_processed, fixture_repo
):
    commits, changes, subjects = classify.load_inputs(fixture_processed, fixture_repo)
    assigned = classify.assign_baseline(commits.copy(), changes, subjects)
    by_hash = assigned.set_index("commit_hash")

    empty_hash = next(h for h, text in subjects.items() if text == "")
    assert by_hash.loc[empty_hash, "commit_type"] == "other"
    merge_hash = assigned.loc[assigned["is_merge"], "commit_hash"].iloc[0]
    assert by_hash.loc[merge_hash, "commit_type"] == "other"
    dependabot = assigned.loc[assigned["author_name"] == "dependabot[bot]"].iloc[0]
    actions = assigned.loc[assigned["author_name"] == "github-actions[bot]"].iloc[0]
    assert dependabot["commit_type"] == "chore"
    assert actions["commit_type"] == "ci"
    assert set(assigned["commit_type"]) <= set(classify.TYPES)


def test_monthly_and_quarterly_trends_are_continuous_and_shares_sum_to_one(sample_run):
    metrics_dir = sample_run.metrics_dir
    monthly = pd.read_csv(metrics_dir / "monthly_trends.csv", parse_dates=["month"])
    shares = pd.read_csv(metrics_dir / "type_share.csv", parse_dates=["month"])
    quarterly = pd.read_csv(metrics_dir / "quarterly_trends.csv", dtype={"quarter": str})
    qshares = pd.read_csv(metrics_dir / "quarterly_type_share.csv", dtype={"quarter": str})

    expected_months = pd.period_range(monthly.month.min(), monthly.month.max(), freq="M")
    assert len(monthly) == len(expected_months)
    assert list(monthly.month.dt.to_period("M")) == list(expected_months)
    assert monthly["commits"].sum() == 300
    assert monthly["merge_commits"].sum() == 95
    assert len(shares) == int((monthly["commits"] > 0).sum())
    assert list(shares.columns) == ["month", *classify.TYPES]
    assert shares[list(classify.TYPES)].sum(axis=1).sub(1).abs().max() < 1e-5

    expected_quarters = pd.period_range(
        quarterly.quarter.min().replace("Q", "Q"), quarterly.quarter.max(), freq="Q"
    )
    assert len(quarterly) == len(expected_quarters)
    assert quarterly["commits"].sum() == 300
    assert quarterly["merge_commits"].sum() == 95
    assert len(qshares) == int((quarterly["commits"] > 0).sum())
    assert list(qshares.columns) == ["quarter", *classify.TYPES]
    assert qshares[list(classify.TYPES)].sum(axis=1).sub(1).abs().max() < 1e-5

    table = pd.read_csv(sample_run.tables_dir / "table_commit_types.csv")
    assert list(table["commit_type"]) == list(classify.TYPES)
    assert int(table["commits"].sum()) == 300
    assert abs(float(table["share"].sum()) - 1.0) < 1e-5


def test_small_aggregate_counts_merges_and_uses_raw_quarter_rows():
    commits = pd.DataFrame(
        {
            "_date": pd.to_datetime(["2024-01-01", "2024-01-31", "2024-02-01"]),
            "commit_hash": ["a", "b", "c"],
            "author_id": ["one", "one", "two"],
            "commit_type": ["fix", "feat", "other"],
            "is_merge": [False, False, True],
            "lines_added": [2, 3, 4],
            "lines_deleted": [1, 0, 2],
        }
    )
    monthly, shares = aggregate(commits, "M", "2024-01", "2024-04")
    assert monthly["commits"].tolist() == [2, 1, 0, 0]
    assert monthly["merge_commits"].tolist() == [0, 1, 0, 0]
    assert monthly.loc[0, "active_authors"] == 1
    assert monthly.loc[1, "merge_share"] == 1.0
    assert len(shares) == 2 and shares[list(classify.TYPES)].sum(axis=1).tolist() == [1.0, 1.0]
    quarterly, qshares = aggregate(commits, "Q", "2024-01", "2024-03")
    assert quarterly["commits"].tolist() == [3]
    assert quarterly["merge_share"].tolist() == [1 / 3]
    assert qshares.loc[0, "fix"] == pytest.approx(1 / 3)


@pytest.mark.parametrize(
    "counts,expected50,expected80",
    [
        ([], 0, 0),
        ([0, 0], 0, 0),
        ([7], 1, 1),
        ([5, 5], 1, 2),
        ([5, 4, 1], 1, 2),
        ([4, 3, 3], 2, 3),
        ([8, 1, 1], 1, 1),
        ([7, 3], 1, 2),
        ([1] * 10, 5, 8),
    ],
)
def test_bus_factor_integer_boundaries(counts, expected50, expected80):
    assert contributor_metrics._bus_factor(counts, 1, 2) == expected50
    assert contributor_metrics._bus_factor(counts, 4, 5) == expected80
    assert contributor_metrics._top_share(counts, 1) == (
        counts[0] / sum(counts) if sum(counts) else 0.0
    )


def test_contributor_summary_shares_and_core_counts_match_bus_factor():
    dates = pd.to_datetime(
        [
            "2023-01-01", "2023-02-01", "2023-03-01", "2023-04-01",
            "2023-05-01", "2024-01-01", "2024-02-01", "2024-03-01",
            "2024-04-01", "2024-05-01",
        ],
        utc=True,
    )
    commits = pd.DataFrame(
        {
            "author_id": ["a", "a", "a", "a", "b", "b", "b", "b", "a", "c"],
            "author_date": dates,
            "lines_added": [1] * 10,
            "lines_deleted": [0] * 10,
        }
    )
    contributors, yearly, bus = contributor_metrics.build_metrics(
        commits, {"a": "Alice", "b": "Bob", "c": "Carol"}
    )
    assert contributors["share"].sum() == pytest.approx(1.0)
    assert contributors["commits"].tolist() == [5, 4, 1]
    assert contributors["is_core"].sum() == 2
    assert bus.set_index("period").loc["all", "bus_factor_80"] == 2
    assert bus.set_index("period").loc["all", "bus_factor_50"] == 1
    assert bus["period"].tolist() == ["all", "2023", "2024"]
    assert bus.set_index("period").loc["2023", "commits"] == 5
    assert bus.set_index("period").loc["2024", "commits"] == 5

    for year, group in yearly.groupby("year"):
        assert group["share"].sum() == pytest.approx(1.0)
        expected_core = int(bus.set_index("period").loc[str(year), "bus_factor_80"])
        assert int(group["is_core"].sum()) == expected_core
        assert len(group) == int(bus.set_index("period").loc[str(year), "authors"])

    empty = pd.DataFrame(columns=["author_id", "author_date", "lines_added", "lines_deleted"])
    c_df, y_df, b_df = contributor_metrics.build_metrics(empty, {})
    assert c_df.empty and y_df.empty and b_df.empty
    assert list(c_df.columns) == contributor_metrics.CONTRIBUTOR_FIELDS


def test_filter_commits_applies_window_merge_and_bot_rules(sample_dir, project_root):
    commits = common.load_commits(sample_dir)
    authors = common.load_authors(sample_dir)
    start, cutoff = common.load_window_config(project_root / "config" / "repos.yaml")
    bots = common.load_bots_config(project_root / "config" / "bots.yaml")
    filtered, stats = common.filter_commits(
        commits,
        start_date=start,
        cutoff_date=cutoff,
        bots_cfg=bots,
        exclude_merges=True,
        exclude_bots=True,
    )
    assert stats["raw"] == 300
    assert stats["merge_excluded"] == 95
    assert stats["bot_excluded"] == 10
    assert stats["included"] == 195
    assert len(filtered) == 195
    assert not filtered["is_merge"].any()
    assert not common.bot_mask(filtered, bots).any()
    assert common.bot_mask(commits, bots).sum() == 12
    common.validate_commits_against_authors(filtered, authors)

    orphan = filtered.head(1).copy()
    orphan.loc[orphan.index[0], "author_id"] = "au_missing"
    with pytest.raises(ValueError, match="authors.csv"):
        common.validate_commits_against_authors(orphan, authors)


def test_release_windows_are_left_open_right_closed_and_zero_interval_has_no_rate():
    commits = pd.DataFrame(
        {
            "repo": ["flask"] * 8,
            "_date": pd.to_datetime(
                ["2024-01-01", "2024-01-10", "2024-01-20", "2024-01-25",
                 "2024-02-10", "2024-02-15", "2024-03-10", "2024-03-15"]
            ),
            "author_id": ["a", "b", "a", "b", "a", "b", "a", "b"],
            "lines_added": [1, 2, 3, 4, 5, 6, 7, 8],
            "lines_deleted": [0, 1, 0, 1, 0, 2, 0, 1],
        }
    )
    rows = [
        ("1.0.0", "2024-01-10", "h1"),
        ("1.1.0", "2024-02-10", "h2"),
        ("1.2.0", "2024-03-10", "h3"),
        ("1.2.1", "2024-03-10", "h4"),
        ("1.3.x", "2024-03-20", "h5"),
    ]
    releases = pd.DataFrame(
        {
            "repo": "flask",
            "tag": [r[0] for r in rows],
            "commit_hash": [r[2] for r in rows],
            "_raw_release_date": [r[1] for r in rows],
            "_release_date": pd.to_datetime([r[1] for r in rows]),
        }
    )
    metrics, anomalies = release_metrics.build_metrics(commits, releases, log=lambda *_: None)
    m = metrics.set_index("tag")
    assert len(m) == 5
    # first release has no preceding window
    assert pd.isna(m.loc["1.0.0", "interval_days"])
    assert pd.isna(m.loc["1.0.0", "commits"])
    assert m.loc["1.0.0", "next_interval_days"] == 31
    assert m.loc["1.0.0", "next_commits"] == 3
    # (Jan 10, Feb 10]: Jan 20, Jan 25 and the boundary date Feb 10
    assert m.loc["1.1.0", "interval_days"] == 31
    assert m.loc["1.1.0", "commits"] == 3
    assert m.loc["1.1.0", "authors"] == 2
    assert m.loc["1.1.0", "lines_added"] == 12
    assert m.loc["1.1.0", "lines_deleted"] == 1
    assert m.loc["1.1.0", "commits_per_day_before"] == pytest.approx(3 / 31)
    assert m.loc["1.1.0", "next_interval_days"] == 29  # leap-year February
    assert m.loc["1.1.0", "next_commits"] == 2
    assert m.loc["1.1.0", "commits_per_day_after"] == pytest.approx(2 / 29)
    # same-day tags: second one has zero-day interval and no rate
    assert m.loc["1.2.1", "interval_days"] == 0
    assert m.loc["1.2.1", "commits"] == 0
    assert m.loc["1.2.1", "authors"] == 0
    assert pd.isna(m.loc["1.2.1", "commits_per_day_before"])
    assert m.loc["1.2.1", "next_interval_days"] == 10
    assert m.loc["1.2.1", "next_commits"] == 1
    assert m.loc["1.2.1", "commits_per_day_after"] == pytest.approx(0.1)
    assert pd.isna(m.loc["1.3.x", "next_interval_days"])
    assert pd.isna(m.loc["1.3.x", "commits_per_day_after"])

    flags = metrics.set_index("tag")["quality_flags"]
    assert "same_day_release" in flags.loc["1.2.0"]
    assert "same_day_release" in flags.loc["1.2.1"]
    assert "series_tag" in flags.loc["1.3.x"]
    counts = anomalies["flag"].value_counts().to_dict()
    assert counts["same_day_release"] == 2
    assert counts["series_tag"] == 1


def test_sample_contributor_and_release_metrics_match_published_checks(sample_run):
    metrics_dir = sample_run.metrics_dir
    contributors = pd.read_csv(metrics_dir / "contributors.csv")
    yearly = pd.read_csv(metrics_dir / "contributors_yearly.csv")
    bus = pd.read_csv(metrics_dir / "bus_factor.csv", dtype={"period": str})
    release = pd.read_csv(metrics_dir / "release_metrics.csv", keep_default_na=False)
    anomalies = pd.read_csv(metrics_dir / "release_anomalies.csv", keep_default_na=False)

    assert len(contributors) == 73
    assert abs(contributors["share"].sum() - 1.0) < 1e-4
    assert int(contributors["is_core"].sum()) == 34
    all_row = bus.loc[bus["period"] == "all"].iloc[0]
    assert (int(all_row["commits"]), int(all_row["authors"])) == (195, 73)
    assert float(all_row["top1_share"]) == pytest.approx(0.312821, abs=1e-6)
    assert float(all_row["top5_share"]) == pytest.approx(0.630769, abs=1e-6)
    assert float(all_row["top10_share"]) == pytest.approx(0.676923, abs=1e-6)
    assert int(all_row["bus_factor_50"]) == 2
    assert int(all_row["bus_factor_80"]) == 34

    for year, group in yearly.groupby("year"):
        assert abs(group["share"].sum() - 1.0) < 1e-4
        bus_row = bus.loc[bus["period"] == str(year)].iloc[0]
        assert int(group["is_core"].sum()) == int(bus_row["bus_factor_80"])
        assert len(group) == int(bus_row["authors"])

    assert len(release) == 69
    assert len(anomalies) == 36
    assert anomalies["flag"].value_counts().to_dict() == {
        "same_day_release": 18,
        "series_tag": 7,
        "version_order_decrease": 4,
        "long_interval": 3,
        "prerelease_tag": 2,
        "shared_commit_hash": 2,
    }
    assert release["release_date"].tolist() == sorted(release["release_date"].tolist())
    assert release.iloc[0]["interval_days"] == "" and release.iloc[0]["commits"] == ""
    assert release.iloc[-1]["next_interval_days"] == ""
    assert all(
        flag in set(row["quality_flags"].split(";"))
        for row in release.loc[release["quality_flags"] != ""].to_dict("records")
        for flag in row["quality_flags"].split(";")
    )
