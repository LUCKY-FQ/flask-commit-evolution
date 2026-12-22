"""Shared fixtures for member E's contract, module and end-to-end tests."""
from __future__ import annotations

import os
import subprocess
import sys
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts.make_fixture_repo import make_fixture_repo

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SAMPLE_DIR = PROJECT_ROOT / "data" / "sample"
CONFIG_PATH = PROJECT_ROOT / "config" / "repos.yaml"


@pytest.fixture(scope="session")
def project_root() -> Path:
    return PROJECT_ROOT


@pytest.fixture(scope="session")
def sample_dir() -> Path:
    return SAMPLE_DIR


@pytest.fixture(scope="session")
def fixture_repo(tmp_path_factory) -> Path:
    """A deterministic tiny Git repository; built once for the test session."""
    base = tmp_path_factory.mktemp("fixture_git")
    return make_fixture_repo(base / "repo")


@pytest.fixture(scope="session")
def fixture_processed(fixture_repo: Path, tmp_path_factory) -> Path:
    """Run A's extractor and cleaner on the synthetic Git repository."""
    from src.collect.clean import clean_all
    from src.collect.common import (
        COMMIT_FIELDS,
        FILE_CHANGE_FIELDS,
        RELEASE_FIELDS,
        write_csv,
    )
    from src.collect.extract_commits import extract_repo

    base = tmp_path_factory.mktemp("fixture_data")
    extracted = base / "extracted"
    processed = base / "processed"
    commits, changes, releases = extract_repo(
        fixture_repo, "flask", "main", None, date(2024, 12, 31)
    )
    write_csv(extracted / "commits_raw.csv", COMMIT_FIELDS, commits)
    write_csv(extracted / "file_changes_raw.csv", FILE_CHANGE_FIELDS, changes)
    write_csv(extracted / "releases_raw.csv", RELEASE_FIELDS, releases)
    counts = clean_all(
        extracted,
        processed,
        base / "not-present-aliases.csv",
        {"data_cutoff": "2024-12-31", "start_date": None},
    )
    assert counts == {"commits": 11, "file_changes": 18, "releases": 5, "authors": 4}
    return processed


@pytest.fixture(scope="session")
def sample_run(tmp_path_factory) -> SimpleNamespace:
    """Execute the complete one-command sample pipeline once for E2E checks."""
    output_dir = tmp_path_factory.mktemp("sample_e2e") / "run"
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    command = [
        sys.executable,
        str(PROJECT_ROOT / "scripts" / "run_all.py"),
        "--data-dir",
        str(SAMPLE_DIR),
        "--output-dir",
        str(output_dir),
    ]
    completed = subprocess.run(
        command,
        cwd=str(PROJECT_ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=240,
    )
    assert completed.returncode == 0, (
        f"run_all failed ({completed.returncode})\nSTDOUT:\n{completed.stdout}\nSTDERR:\n{completed.stderr}"
    )
    return SimpleNamespace(
        output_dir=output_dir,
        metrics_dir=output_dir / "metrics",
        figures_dir=output_dir / "figures",
        tables_dir=output_dir / "tables",
        stdout=completed.stdout,
        stderr=completed.stderr,
    )
