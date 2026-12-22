"""Member E: collection helpers, synthetic fixture and the frozen data contract."""
from __future__ import annotations

import csv
import hashlib
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from src.analyze.classify import TYPES
from src.collect.clean import build_author_identity
from src.collect.common import (
    AUTHOR_FIELDS,
    COMMIT_FIELDS,
    FILE_CHANGE_FIELDS,
    RELEASE_FIELDS,
    in_window,
    is_doc_file,
    is_test_file,
    iso_datetime,
    parse_date,
)
from src.collect.make_sample import make_sample


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def _header(path: Path) -> list[str]:
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        return next(csv.reader(fh))


def test_file_classifiers_and_utc_window_boundaries():
    for path in ("tests/test_app.py", "testing/helper.py", "src/test_x.py", "src/foo_test.py", "conftest.py"):
        assert is_test_file(path), path
    for path in ("src/app.py", "latest/helper_app.py", "src/contest.py"):
        assert not is_test_file(path), path

    for path in ("docs/guide.rst", "doc/index.html", "README.md", "src/CHANGES.txt", "notes.adoc"):
        assert is_doc_file(path), path
    assert is_doc_file("src/readme_parser.py")  # name prefix rule from the contract
    assert not is_doc_file("src/app.py")

    # 00:30 at UTC+8 is still the previous day in UTC.
    local = datetime(2024, 1, 1, 0, 30, tzinfo=timezone(timedelta(hours=8)))
    assert iso_datetime(local) == "2023-12-31T16:30:00+00:00"
    assert in_window(local, None, date(2023, 12, 31))
    assert not in_window(local, None, date(2023, 12, 30))
    assert not in_window(local, date(2024, 1, 1), date(2024, 12, 31))
    assert in_window(local, date(2023, 12, 31), date(2023, 12, 31))
    assert parse_date(None) is None
    assert parse_date("2024-02-29") == date(2024, 2, 29)
    assert parse_date(date(2024, 1, 1)) == date(2024, 1, 1)


def test_author_identity_merges_emails_by_casefold_name_and_uses_alias():
    commits = [
        {"author_name": "Alice", "author_email": "A@Example.COM"},
        {"author_name": "Alice", "author_email": "a@example.com"},
        {"author_name": "Alice", "author_email": "alice+work@example.com"},
        {"author_name": "Totally Different", "author_email": "alias@example.com"},
        {"author_name": "Bob", "author_email": "bob@example.com"},
    ]
    aliases = {"alias@example.com": "alice"}
    authors, email_to_id = build_author_identity(commits, aliases)

    assert len(authors) == 2
    alice = next(row for row in authors if row["author_id"] == email_to_id["a@example.com"])
    assert alice["canonical_name"] == "Alice"
    assert set(alice["emails"].split(";")) == {
        "a@example.com",
        "alias@example.com",
        "alice+work@example.com",
    }
    assert all(email == email.lower() for email in alice["emails"].split(";"))
    expected_id = "au_" + hashlib.sha1("alice".encode("utf-8")).hexdigest()[:10]
    assert alice["author_id"] == expected_id
    # The upper-case input email is looked up in its normalized lowercase form.
    assert email_to_id["a@example.com"] == expected_id
    assert email_to_id["alias@example.com"] == expected_id
    assert email_to_id["alice+work@example.com"] == expected_id
    bob = next(row for row in authors if row["canonical_name"] == "Bob")
    assert bob["author_id"] == email_to_id["bob@example.com"]
    assert bob["author_id"] != expected_id


def test_extract_then_clean_fixture_repository(fixture_repo, fixture_processed):
    commits = _rows(fixture_processed / "commits.csv")
    changes = _rows(fixture_processed / "file_changes.csv")
    authors = _rows(fixture_processed / "authors.csv")
    releases = _rows(fixture_processed / "releases.csv")

    assert len(commits) == 11
    assert sum(row["is_merge"] == "True" for row in commits) == 1
    assert sum(row["is_merge"] == "False" for row in commits) == 10
    # Bots and merge commits are retained in the frozen source tables.
    assert any("dependabot[bot]" == row["author_name"] for row in commits)
    assert any("github-actions[bot]" == row["author_name"] for row in commits)
    assert any(row["is_merge"] == "True" for row in commits)

    assert len(authors) == 4
    alice_rows = [row for row in authors if row["canonical_name"] == "Alice Zhang"]
    assert len(alice_rows) == 1
    alice = alice_rows[0]
    assert set(alice["emails"].split(";")) == {"alice@example.com", "alice+work@example.com"}
    alice_commits = [row for row in commits if row["author_id"] == alice["author_id"]]
    assert len(alice_commits) == 6
    assert {row["author_email"] for row in alice_commits} == {
        "alice@example.com",
        "alice+work@example.com",
    }

    work_email_row = next(
        row for row in commits if row["author_email"] == "alice+work@example.com"
        and row["author_date"].startswith("2024-02-15")
    )
    assert work_email_row["author_date"] == "2024-02-15T08:30:00+00:00"
    assert all(row["author_date"].endswith("+00:00") for row in commits)

    # All source tables use the exact frozen columns.
    assert _header(fixture_processed / "commits.csv") == COMMIT_FIELDS
    assert _header(fixture_processed / "file_changes.csv") == FILE_CHANGE_FIELDS
    assert _header(fixture_processed / "releases.csv") == RELEASE_FIELDS
    assert _header(fixture_processed / "authors.csv") == AUTHOR_FIELDS

    commit_hashes = {row["commit_hash"] for row in commits}
    assert len(commit_hashes) == len(commits)
    assert len(changes) == 18
    for change in changes:
        assert change["commit_hash"] in commit_hashes
        assert change["change_type"] in {"A", "D", "M", "T"}
        assert change["is_test_file"] == str(is_test_file(change["file_path"]))
        assert change["is_doc_file"] == str(is_doc_file(change["file_path"]))
    assert any(change["is_test_file"] == "True" for change in changes)
    assert any(change["is_doc_file"] == "True" for change in changes)
    assert {change["change_type"] for change in changes} >= {"A", "M", "D"}

    by_tag = {row["tag"]: row for row in releases}
    assert len(releases) == 5
    # Lightweight tag -> commit date; annotated tag -> tagger date.
    assert by_tag["v0.1.0"]["release_date"] == "2024-01-10"
    assert by_tag["v1.0.0"]["release_date"] == "2024-03-01"
    assert by_tag["v1.0.0"]["commit_hash"].startswith("03ed0bd")
    commit_dates = {row["commit_hash"]: row["author_date"] for row in commits}
    assert commit_dates[by_tag["v1.0.0"]["commit_hash"]].startswith("2024-02-15")
    assert [row["release_date"] for row in releases] == sorted(
        row["release_date"] for row in releases
    )


def test_extract_applies_start_and_cutoff_in_utc(fixture_repo):
    from src.collect.extract_commits import extract_repo

    commits, changes, releases = extract_repo(
        fixture_repo, "flask", "main", date(2024, 3, 1), date(2024, 3, 31)
    )
    assert [row["author_date"][:10] for row in commits] == ["2024-03-05"]
    assert len(changes) == 1
    assert [row["tag"] for row in releases] == ["v1.0.0", "v1.0.1"]
    assert all(row["is_merge"] is False for row in commits)

    # The empty commit message from the fixture is still a real subject.
    from src.analyze.classify import read_subjects

    subjects = read_subjects(fixture_repo)
    assert "" in subjects.values()
    assert any(value.startswith("Merge branch") for value in subjects.values())


def test_make_sample_is_deterministic_and_referential(fixture_processed, tmp_path):
    first = tmp_path / "first"
    second = tmp_path / "second"
    counts_a = make_sample(fixture_processed, first, n_commits=5, seed=42)
    counts_b = make_sample(fixture_processed, second, n_commits=5, seed=42)
    assert counts_a == counts_b
    assert counts_a["commits"] == 5
    assert counts_a["releases"] == 5
    for name in ("commits.csv", "file_changes.csv", "releases.csv", "authors.csv", "README.md"):
        assert (first / name).read_bytes() == (second / name).read_bytes(), name

    commits = _rows(first / "commits.csv")
    changes = _rows(first / "file_changes.csv")
    authors = _rows(first / "authors.csv")
    releases = _rows(first / "releases.csv")
    hashes = {row["commit_hash"] for row in commits}
    assert len(hashes) == 5
    assert all(row["commit_hash"] in hashes for row in changes)
    assert {row["author_id"] for row in authors} == {row["author_id"] for row in commits}
    assert len(releases) == 5
    assert [row["author_date"] for row in commits] == sorted(
        row["author_date"] for row in commits
    )


def test_tracked_sample_obeys_documented_data_contract(sample_dir):
    cutoff = date(2026, 11, 30)
    commits = _rows(sample_dir / "commits.csv")
    changes = _rows(sample_dir / "file_changes.csv")
    authors = _rows(sample_dir / "authors.csv")
    releases = _rows(sample_dir / "releases.csv")
    assert _header(sample_dir / "commits.csv") == COMMIT_FIELDS
    assert _header(sample_dir / "file_changes.csv") == FILE_CHANGE_FIELDS
    assert _header(sample_dir / "releases.csv") == RELEASE_FIELDS
    assert _header(sample_dir / "authors.csv") == AUTHOR_FIELDS
    assert len(commits) == 300
    assert len({row["commit_hash"] for row in commits}) == len(commits)

    author_ids = {row["author_id"] for row in authors}
    assert len(author_ids) == len(authors)
    assert all(re.fullmatch(r"au_[0-9a-f]{10}", row["author_id"]) for row in authors)
    for row in authors:
        assert row["canonical_name"].strip()
        emails = row["emails"].split(";")
        assert emails and all(email and email == email.lower() for email in emails)

    for row in commits:
        assert row["repo"] == "flask"
        assert re.fullmatch(r"[0-9a-f]{40}", row["commit_hash"])
        assert row["author_id"] in author_ids
        assert row["author_email"] == row["author_email"].lower()
        parsed = datetime.fromisoformat(row["author_date"])
        assert parsed.utcoffset() == timedelta(0)
        assert parsed.date() <= cutoff
        assert row["is_merge"] in {"True", "False"}
        assert row["commit_type"] in {"", *TYPES}
        for column in ("lines_added", "lines_deleted", "files_changed"):
            assert row[column].isdigit() and int(row[column]) >= 0

    commit_hashes = {row["commit_hash"] for row in commits}
    for row in changes:
        assert row["commit_hash"] in commit_hashes
        assert row["repo"] == "flask"
        assert row["change_type"] in {"A", "M", "D", "T"}
        assert row["is_test_file"] in {"True", "False"}
        assert row["is_doc_file"] in {"True", "False"}
        assert row["is_test_file"] == str(is_test_file(row["file_path"]))
        assert row["is_doc_file"] == str(is_doc_file(row["file_path"]))
        assert row["lines_added"].isdigit() and row["lines_deleted"].isdigit()

    for row in releases:
        assert row["repo"] == "flask"
        released = datetime.strptime(row["release_date"], "%Y-%m-%d").date()
        assert released <= cutoff
        assert re.fullmatch(r"[0-9a-f]{40}", row["commit_hash"])
        assert row["tag"]
    assert len({row["tag"] for row in releases}) == len(releases)
