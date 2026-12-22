"""Member E: visualization inputs, figure artefacts and report summary tables."""
from __future__ import annotations

import pandas as pd
import pytest
from PIL import Image

from src.viz import sample_metrics, style
from src.viz.make_tables import write_tables
from scripts.run_all import FIGURE_NAMES


def test_sample_metrics_keep_zero_months_and_respect_cutoff(sample_dir):
    cutoff = pd.Timestamp("2026-11-30")
    commits, releases, authors = sample_metrics.read_source(sample_dir, cutoff)
    assert len(commits) == 300
    assert (commits["author_date"] < cutoff + pd.Timedelta(days=1)).all()
    assert set(commits["commit_type"]) == {sample_metrics.UNCLASSIFIED}
    assert len(authors) == 77
    assert len(releases) == 69
    assert releases["release_date"].max() <= cutoff

    monthly, shares = sample_metrics.monthly_metrics(commits, cutoff)
    expected = pd.date_range(commits["month"].min(), cutoff, freq="MS", name="month")
    assert monthly.index.equals(expected)
    assert len(monthly) == 200
    assert int(monthly["commits"].sum()) == 300
    assert int((monthly["commits"] == 0).sum()) == 75
    active = monthly["commits"] > 0
    assert len(shares.loc[active]) == 125
    assert shares.loc[active].sum(axis=1).sub(1).abs().max() < 1e-9
    assert shares.loc[~active, sample_metrics.UNCLASSIFIED].isna().all()

    concentration, totals = sample_metrics.contributor_metrics(commits, authors, monthly.index)
    assert concentration.index.equals(monthly.index)
    assert concentration.loc[active, "bus50"].ge(1).all()
    assert concentration.loc[active, "bus80"].ge(1).all()
    assert (concentration.loc[active, "bus80"] >= concentration.loc[active, "bus50"]).all()
    assert int(totals["commits"].sum()) == 300
    assert totals["commits"].is_monotonic_decreasing
    assert totals["canonical_name"].notna().all()


def test_source_retention_and_release_window_helpers_handle_edges():
    # Two submissions on the same day count as two observations.  A second
    # submission after 12 months does not count as retained for the 2020 cohort.
    frames = []
    for author, dates in {
        "new": ["2020-01-01T00:00:00Z", "2020-06-01T00:00:00Z"],
        "late": ["2020-03-01T00:00:00Z", "2021-04-01T00:00:00Z"],
        "only": ["2020-02-01T00:00:00Z"],
        "old": ["2018-01-01T00:00:00Z", "2018-05-01T00:00:00Z"],
        "too_new": ["2026-01-01T00:00:00Z", "2026-02-01T00:00:00Z"],
    }.items():
        for value in dates:
            frames.append({"author_id": author, "author_date": value})
    commits = pd.DataFrame(frames)
    commits["author_date"] = pd.to_datetime(commits["author_date"], utc=True).dt.tz_localize(None)
    cohorts = sample_metrics.retention_metrics(commits, pd.Timestamp("2026-11-30"))
    assert int(cohorts.loc[2020, "eligible"]) == 3
    assert int(cohorts.loc[2020, "retained"]) == 1
    assert cohorts.loc[2020, "retention"] == pytest.approx(1 / 3)
    assert int(cohorts.loc[2026, "eligible"]) == 0
    assert pd.isna(cohorts.loc[2026, "retention"])

    small = pd.DataFrame(
        {
            "author_id": ["a", "b", "a"],
            "author_date": pd.to_datetime(["2024-01-20", "2024-02-10", "2024-03-10"]),
            "lines_added": [1, 2, 3],
            "lines_deleted": [0, 1, 2],
        }
    )
    releases = pd.DataFrame(
        {"tag": ["1.0.0", "1.1.0"], "release_date": pd.to_datetime(["2024-02-10", "2024-03-10"])}
    )
    windows = sample_metrics.release_metrics(small, releases)
    assert windows["interval_days"].iloc[1] == 29
    assert windows["commits"].iloc[1] == 1  # only Mar 10 lies after the first release
    assert pd.isna(windows["interval_days"].iloc[0])


def test_write_tables_creates_report_summaries(tmp_path):
    monthly = pd.DataFrame(
        {
            "commits": [1, 2],
            "lines_added": [10, 20],
            "lines_deleted": [2, 3],
        },
        index=pd.to_datetime(["2024-01-01", "2024-02-01"]),
    )
    monthly.index.name = "month"
    contributors = pd.DataFrame(
        {"author_id": ["a", "b"], "canonical_name": ["Alice", "Bob"], "commits": [2, 1]}
    )
    releases = pd.DataFrame(
        {
            "tag": ["1.0.0", "1.1.0"],
            "release_date": pd.to_datetime(["2024-01-10", "2024-02-10"]),
            "interval_days": [None, 31],
            "commits": [None, 2],
        }
    )
    write_tables(tmp_path, monthly, contributors, releases)
    annual = pd.read_csv(tmp_path / "annual_activity.csv")
    assert list(annual.columns) == ["year", "commits", "lines_added", "lines_deleted", "net_lines"]
    assert annual.loc[0, "net_lines"] == 25
    top = pd.read_csv(tmp_path / "top_contributors.csv")
    assert top["canonical_name"].tolist() == ["Alice", "Bob"]
    windows = pd.read_csv(tmp_path / "release_windows.csv")
    assert windows["tag"].tolist() == ["1.0.0", "1.1.0"]
    assert pd.isna(windows.loc[0, "interval_days"]) and windows.loc[1, "interval_days"] == 31


def test_sample_pipeline_produces_six_300dpi_png_and_svg_pairs(sample_run):
    for name in FIGURE_NAMES:
        png = sample_run.figures_dir / f"{name}.png"
        svg = sample_run.figures_dir / f"{name}.svg"
        assert png.is_file() and png.stat().st_size > 10_000, png
        assert svg.is_file() and svg.stat().st_size > 5_000, svg
        with Image.open(png) as image:
            assert image.format == "PNG"
            assert image.width > 1000 and image.height > 500
            assert image.info["dpi"][0] == pytest.approx(300, abs=1)
        text = svg.read_text(encoding="utf-8")
        assert "<svg" in text[:1000] and "</svg>" in text[-2000:]

    annual = pd.read_csv(sample_run.tables_dir / "annual_activity.csv")
    assert {"year", "commits", "net_lines"} <= set(annual.columns)
    top = pd.read_csv(sample_run.tables_dir / "top_contributors.csv")
    assert len(top) == 10
    windows = pd.read_csv(sample_run.tables_dir / "release_windows.csv")
    assert len(windows) == 69
    types = pd.read_csv(sample_run.tables_dir / "table_commit_types.csv")
    assert len(types) == 8


def test_style_defaults_are_report_quality():
    assert style.DPI == 300
    assert style.CHINESE_FONTS
