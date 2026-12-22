"""Build a tiny, deterministic Git repository used by the test suite.

The fixture deliberately contains the edge cases that are easy to miss when
working only with ``data/sample``:

* two emails (and a case variant of the display name) for one person;
* regular bot commits from more than one bot account;
* a non-fast-forward merge commit;
* an empty commit and an empty commit message;
* lightweight and annotated tags, with tagger date differing from commit date;
* added, modified and deleted files, including tests and documentation.

Only synthetic content and identities are written.  Nothing here reads or
touches the course repository, the network, or an existing Flask clone.
"""
from __future__ import annotations

import argparse
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DEST = PROJECT_ROOT / "data" / "processed" / "fixture_repo"


class FixtureGitError(RuntimeError):
    """Raised when a fixture Git command fails."""


def _git(repo: Path, *args: str, env: dict[str, str] | None = None) -> str:
    """Run one Git command in *repo* with deterministic, non-interactive settings."""
    full_env = os.environ.copy()
    full_env.update(
        {
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_CONFIG_NOSYSTEM": "0",
            "LC_ALL": "C.UTF-8",
        }
    )
    if env:
        full_env.update(env)
    proc = subprocess.run(
        ["git", "-C", str(repo), "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false", *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=full_env,
    )
    if proc.returncode != 0:
        raise FixtureGitError(
            f"git {' '.join(args)} failed ({proc.returncode}):\n{proc.stderr.strip()}"
        )
    return proc.stdout


def _commit_env(name: str, email: str, date: str) -> dict[str, str]:
    return {
        "GIT_AUTHOR_NAME": name,
        "GIT_AUTHOR_EMAIL": email,
        "GIT_AUTHOR_DATE": date,
        "GIT_COMMITTER_NAME": name,
        "GIT_COMMITTER_EMAIL": email,
        "GIT_COMMITTER_DATE": date,
    }


def _remove_tree(path: Path) -> None:
    """Remove a previously generated fixture, including read-only Git objects."""
    def make_writable_and_retry(func, target, _exc_info):
        os.chmod(target, stat.S_IWRITE | stat.S_IREAD)
        func(target)

    shutil.rmtree(path, onerror=make_writable_and_retry)


def _write_files(repo: Path, files: dict[str, str | None]) -> None:
    for relative, content in files.items():
        target = repo / relative
        if content is None:
            if target.exists():
                target.unlink()
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        # newline="\n" keeps fixture blobs identical on Windows and Linux.
        target.write_text(content, encoding="utf-8", newline="\n")


def _commit(
    repo: Path,
    *,
    message: str,
    date: str,
    author: tuple[str, str],
    files: dict[str, str | None] | None = None,
) -> str:
    if files:
        _write_files(repo, files)
    _git(repo, "add", "-A")
    name, email = author
    _git(
        repo,
        "commit",
        "--no-verify",
        "--allow-empty",
        "--allow-empty-message",
        "-m",
        message,
        env=_commit_env(name, email, date),
    )
    return _git(repo, "rev-parse", "HEAD").strip()


def make_fixture_repo(dest: str | Path, *, force: bool = False) -> Path:
    """Create the synthetic repository at *dest* and return its path.

    ``force=True`` regenerates an existing destination.  Without it an existing
    path is never overwritten.
    """
    dest = Path(dest).expanduser().resolve()
    if dest.exists():
        if not force:
            raise FileExistsError(f"fixture destination already exists: {dest}")
        if dest.is_dir():
            _remove_tree(dest)
        else:
            dest.unlink()
    dest.mkdir(parents=True, exist_ok=True)

    # Start from a repository with no user-level hooks or signing surprises.
    _git(dest, "init", "-b", "main")
    for key, value in [
        ("user.name", "Fixture Author"),
        ("user.email", "fixture@example.com"),
        ("commit.gpgsign", "false"),
        ("tag.gpgsign", "false"),
        ("core.autocrlf", "false"),
        ("core.quotepath", "false"),
    ]:
        _git(dest, "config", key, value)

    alice = ("Alice Zhang", "alice@example.com")
    alice_work = ("alice zhang", "alice+work@example.com")
    bob = ("Bob Li", "bob@example.com")
    dependabot = (
        "dependabot[bot]",
        "49699333+dependabot[bot]@users.noreply.github.com",
    )
    github_actions = (
        "github-actions[bot]",
        "41898282+github-actions[bot]@users.noreply.github.com",
    )

    _commit(
        dest,
        message="Initial commit: add demo application",
        date="2024-01-10T09:00:00+00:00",
        author=alice,
        files={
            "README.md": "# Fixture project\n\nA small repository for parser tests.\n",
            "src/app.py": "def greet(name):\n    return f'Hello, {name}!'\n",
            "tests/test_app.py": "from src.app import greet\n\ndef test_greet():\n    assert greet('x') == 'Hello, x!'\n",
            "docs/.gitkeep": "",
            "legacy.txt": "remove me later\n",
        },
    )
    _git(dest, "tag", "v0.1.0")  # lightweight: release date is the commit date

    _commit(
        dest,
        message="docs: explain the public greeting helper",
        date="2024-02-15T10:30:00+02:00",  # 08:30 UTC, exercises UTC conversion
        author=alice_work,
        files={
            "docs/guide.md": "# Guide\n\nCall `greet` with a display name.\n",
            "src/app.py": "def greet(name):\n    return f'Hello, {name}!'\n\n\n"
            "def farewell(name):\n    return f'Goodbye, {name}!'\n",
            "tests/test_app.py": "from src.app import farewell, greet\n\n"
            "def test_greet():\n    assert greet('x') == 'Hello, x!'\n\n"
            "def test_farewell():\n    assert farewell('x') == 'Goodbye, x!'\n",
        },
    )
    # Annotated tag: the tagger date (March 1) is deliberately not the commit date.
    _git(
        dest,
        "tag",
        "-a",
        "v1.0.0",
        "-m",
        "Release v1.0.0",
        env={
            "GIT_COMMITTER_NAME": "Alice Zhang",
            "GIT_COMMITTER_EMAIL": "alice@example.com",
            "GIT_COMMITTER_DATE": "2024-03-01T12:00:00+00:00",
        },
    )

    _commit(
        dest,
        message="chore(deps): bump demo dependency",
        date="2024-03-05T07:00:00+00:00",
        author=dependabot,
        files={"requirements.txt": "demo==1.1.0\n"},
    )
    _git(dest, "tag", "v1.0.1")

    # A normal feature branch, merged without fast-forward.
    _git(dest, "checkout", "-b", "feature/add-export")
    _commit(
        dest,
        message="feat(export): add export endpoint",
        date="2024-04-01T08:00:00+00:00",
        author=bob,
        files={
            "src/export.py": "def export():\n    return {'status': 'ok'}\n",
            "tests/test_export.py": "from src.export import export\n\n"
            "def test_export():\n    assert export() == {'status': 'ok'}\n",
        },
    )
    _commit(
        dest,
        message="test(export): cover the empty result",
        date="2024-04-02T08:00:00+00:00",
        author=alice_work,
        files={
            "tests/test_export.py": "from src.export import export\n\n"
            "def test_export():\n    assert export() == {'status': 'ok'}\n\n"
            "def test_export_is_a_dict():\n    assert isinstance(export(), dict)\n"
        },
    )

    _git(dest, "checkout", "main")
    _commit(
        dest,
        message="fix: handle an empty greeting name",
        date="2024-04-03T08:00:00+00:00",
        author=bob,
        files={
            "src/app.py": "def greet(name):\n    name = name or 'stranger'\n    return f'Hello, {name}!'\n\n\n"
            "def farewell(name):\n    return f'Goodbye, {name}!' if name else 'Goodbye!'\n"
        },
    )
    _git(
        dest,
        "merge",
        "--no-ff",
        "--no-verify",
        "-m",
        "Merge branch 'feature/add-export'",
        "feature/add-export",
        env=_commit_env(*alice, "2024-04-05T09:00:00+00:00"),
    )
    _git(dest, "tag", "v1.1.0")

    _commit(
        dest,
        message="",  # empty subject: classification must fall back to other
        date="2024-04-10T09:00:00+00:00",
        author=bob,
        files={"src/silent.py": "# an empty commit message is allowed here\n"},
    )

    _commit(
        dest,
        message="refactor: remove the legacy helper file",
        date="2024-04-12T09:00:00+00:00",
        author=alice,
        files={"legacy.txt": None},
    )

    _commit(
        dest,
        message="ci: add workflow for the synthetic checks",
        date="2024-04-15T09:00:00+00:00",
        author=github_actions,
        files={
            ".github/workflows/ci.yml": "name: synthetic\non: [push]\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo ok\n"
        },
    )
    _git(
        dest,
        "tag",
        "-a",
        "v1.2.0rc1",
        "-m",
        "Release candidate",
        env={
            "GIT_COMMITTER_NAME": "Alice Zhang",
            "GIT_COMMITTER_EMAIL": "alice@example.com",
            "GIT_COMMITTER_DATE": "2024-04-16T12:00:00+00:00",
        },
    )

    _commit(
        dest,
        message="chore(release): keep an empty marker commit",
        date="2024-04-20T09:00:00+00:00",
        author=alice,
        files={},
    )

    if _git(dest, "status", "--porcelain").strip():
        raise FixtureGitError("fixture repository has an unexpected dirty working tree")
    return dest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dest", type=Path, default=DEFAULT_DEST, help="fixture 仓库输出目录")
    parser.add_argument("--force", action="store_true", help="覆盖已存在的 fixture 目录")
    args = parser.parse_args(argv)
    dest = make_fixture_repo(args.dest, force=args.force)
    print(f"[fixture] 已生成合成 Git 仓库：{dest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
