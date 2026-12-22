"""Member E: one-command reproduction, output verification and contribution appendix."""
from __future__ import annotations

import csv
import subprocess
import sys
from pathlib import Path

import pytest

from scripts import export_contributions
from scripts.run_all import FIGURE_NAMES


def test_sample_pipeline_writes_every_expected_artifact(sample_run):
    assert "全部阶段完成" in sample_run.stdout
    expected_metrics = {
        "monthly_trends.csv",
        "quarterly_trends.csv",
        "type_share.csv",
        "quarterly_type_share.csv",
        "contributors.csv",
        "contributors_yearly.csv",
        "bus_factor.csv",
        "release_metrics.csv",
        "release_anomalies.csv",
    }
    assert expected_metrics <= {p.name for p in sample_run.metrics_dir.iterdir()}
    assert (sample_run.output_dir / "commits_typed.csv").is_file()
    for name in FIGURE_NAMES:
        assert (sample_run.figures_dir / f"{name}.png").stat().st_size > 0
        assert (sample_run.figures_dir / f"{name}.svg").stat().st_size > 0
    for name in (
        "table_commit_types.csv",
        "annual_activity.csv",
        "top_contributors.csv",
        "release_windows.csv",
        "contribution_appendix.csv",
    ):
        assert (sample_run.tables_dir / name).is_file(), name
    # The default full-mode run targets report/; the sample run stays isolated.
    assert sample_run.output_dir != sample_run.tables_dir


def test_commits_typed_keeps_contract_columns_and_only_fills_types(sample_run, sample_dir):
    def read(path):
        with path.open(encoding="utf-8", newline="") as fh:
            return list(csv.DictReader(fh))

    source = read(sample_dir / "commits.csv")
    typed = read(sample_run.output_dir / "commits_typed.csv")
    assert len(typed) == len(source) == 300
    assert list(typed[0]) == list(source[0])
    assert [row["commit_hash"] for row in typed] == [row["commit_hash"] for row in source]
    assert all(row["commit_type"] for row in typed)
    for old, new in zip(source, typed):
        for key in old:
            if key != "commit_type":
                assert old[key] == new[key], key


def test_contribution_appendix_matches_git_shortlog(fixture_repo, tmp_path):
    rows = export_contributions.shortlog_rows(fixture_repo)
    counts = {row["author"]: row["commits"] for row in rows}
    assert counts == {
        "Alice Zhang": 3,
        "Bob Li": 3,
        "alice zhang": 2,
        "dependabot[bot]": 1,
        "github-actions[bot]": 1,
    }
    assert sum(row["commits"] for row in rows) == 10  # merge commit excluded
    assert [row["rank"] for row in rows] == [1, 2, 3, 4, 5]
    assert abs(sum(float(row["share"]) for row in rows) - 1.0) < 1e-5

    output = tmp_path / "nested" / "contribution_appendix.csv"
    assert export_contributions.write_appendix(rows, output) == 5
    with output.open(encoding="utf-8", newline="") as fh:
        written = list(csv.DictReader(fh))
    assert list(written[0]) == export_contributions.FIELDS
    assert [(row["author"], int(row["commits"])) for row in written] == [
        (row["author"], row["commits"]) for row in rows
    ]
    assert sum(int(row["commits"]) for row in written) == 10

    included = export_contributions.shortlog_rows(fixture_repo, include_merges=True)
    assert sum(row["commits"] for row in included) == 11
    assert export_contributions.main(
        ["--repo", str(fixture_repo), "--output", str(tmp_path / "cli.csv")]
    ) == 0
    assert (tmp_path / "cli.csv").read_text(encoding="utf-8").startswith("rank,author,commits,share\n")


def test_published_contribution_appendix_matches_current_head(sample_run, project_root):
    path = sample_run.tables_dir / "contribution_appendix.csv"
    with path.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    total = sum(int(row["commits"]) for row in rows)
    rev_count = subprocess.check_output(
        ["git", "-C", str(project_root), "rev-list", "--count", "--no-merges", "HEAD"],
        text=True,
    ).strip()
    assert total == int(rev_count)
    assert [int(row["rank"]) for row in rows] == list(range(1, len(rows) + 1))
    assert abs(sum(float(row["share"]) for row in rows) - 1.0) < 1e-4


def test_run_all_help_lists_reproduction_modes():
    proc = subprocess.run(
        [sys.executable, "scripts/run_all.py", "--help"],
        cwd=str(Path(__file__).resolve().parents[1]),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert proc.returncode == 0
    assert "--data-dir" in proc.stdout and "--skip-clone" in proc.stdout
