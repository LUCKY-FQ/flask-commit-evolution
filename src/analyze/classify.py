"""按文件用途与 Git 提交标题为 Flask 提交标注维护类型。"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

import pandas as pd

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from src.analyze import metrics_common as common
from src.collect.common import COMMIT_FIELDS, FILE_CHANGE_FIELDS

TYPES = ("feat", "fix", "docs", "test", "refactor", "chore", "ci", "other")
DEFAULT_REPO = common.PROJECT_ROOT / "data/raw/flask"
RULES = [
    ("ci", r"\b(ci|travis|appveyor|github[ -]actions|workflow[s]?)\b"),
    ("chore", r"^(bump|release|start version|prepare release|revert)\b|"
              r"\b(dependencies|requirements|pre-commit|pep ?8|mypy|flake8|project metadata|copyright)\b"),
    ("docs", r"\b(docstrings?|typos?|spelling|grammar|comments?)\b|"
             r"^(docs?|document(?:ed|ation)?|(?:fix|update) docs?)\b"),
    ("test", r"^(?:add(?:ed)?|fix(?:ed)?|update|move|write) (?:a )?(?:tests?|testcases?|fixtures?)\b"),
    ("fix", r"\b(fix(?:ed|es|ing)?|bugs?|regression|incorrect|prevent|correct(?:ed)?|avoid|"
            r"(?:do not|don't|never) allow)\b"),
    ("refactor", r"\b(refactor(?:ed|ing)?|rework|rewrite|simplif(?:y|ied)|rename[ds]?|"
                 r"mov(?:e|ed|ing)|split|clean ?ups?|remove[ds]? (?:unused|deprecated))\b"),
    ("feat", r"\b(add(?:ed|s|ing)?|support(?:ed|s|ing)?|implement(?:ed|s)?|introduce[ds]?|"
             r"allow(?:ed|s)?|enable[ds]?|provide[ds]?)\b"),
]


def read_subjects(repo_dir: Path) -> dict[str, str]:
    """契约未包含 message。一次读取全部标题，按 SHA 连接，避免逐条调用 Git。"""
    if not (repo_dir / ".git").exists():
        return {}
    log = subprocess.check_output(
        ["git", "-C", str(repo_dir), "log", "--all", "-z", "--format=%H%x09%s"],
        encoding="utf-8", errors="replace",
    )
    return dict(record.split("\t", 1) for record in log.split("\0") if record)


def file_kind(change) -> str:
    path = change.file_path.lower()
    if path.startswith(".github/workflows/") or path in {
        ".travis.yml", ".appveyor.yml", "appveyor.yml", ".pre-commit-config.yaml",
    }:
        return "ci"
    # requirements/*.txt 在契约中也会被标为文档，依赖清单优先。
    if path.startswith(("requirements/", "requirements-", ".github/dependabot.")) or path in {
        "requirements.txt", "pyproject.toml", "setup.py", "setup.cfg", "tox.ini",
        "manifest.in", "makefile", ".gitignore", "authors", "license",
    }:
        return "chore"
    if change.is_test_file or "testsuite" in path.split("/") or path == "run-tests.py":
        return "test"
    return "docs" if change.is_doc_file else "source"


def classify(subject: str, kinds: set[str], is_merge: bool) -> str:
    if is_merge:
        return "other"
    if len(kinds) == 1 and "source" not in kinds:
        return next(iter(kinds))
    title = subject.strip().lower()
    prefix = re.match(r"^(\w+)(?:\([^)]*\))?!?:", title)
    if prefix and prefix[1] in TYPES:
        return prefix[1]
    for label, pattern in RULES:
        if re.search(pattern, title):
            return label
    return "other"


def load_inputs(data_dir: Path, repo_dir: Path):
    commits = common.load_commits(data_dir)
    common.require_columns(commits, COMMIT_FIELDS, "commits.csv")
    if commits.empty or commits.duplicated(["repo", "commit_hash"]).any():
        raise ValueError("提交表为空或存在重复的 (repo, commit_hash)")
    changes = pd.read_csv(data_dir / "file_changes.csv", keep_default_na=False,
                          dtype={"is_test_file": bool, "is_doc_file": bool})
    common.require_columns(changes, FILE_CHANGE_FIELDS, "file_changes.csv")
    return commits, changes, read_subjects(repo_dir)


def assign_baseline(commits, changes, subjects) -> pd.DataFrame:
    kinds = defaultdict(set)
    for change in changes.itertuples(index=False):
        kinds[change.repo, change.commit_hash].add(file_kind(change))

    missing = (~commits["is_merge"] & ~commits["commit_hash"].isin(subjects)).sum()
    if missing:
        print(f"[B] {missing} 条非合并提交缺少标题，仅按路径分类。请检查本地 Flask 仓库。", file=sys.stderr)
    commits["commit_type"] = [
        classify(subjects.get(c.commit_hash, ""), kinds[c.repo, c.commit_hash], c.is_merge)
        for c in commits.itertuples(index=False)
    ]
    return commits


def classify_commits(data_dir: Path, repo_dir: Path) -> pd.DataFrame:
    return assign_baseline(*load_inputs(data_dir, repo_dir))


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--data-dir", type=common.resolve_path, default=common.DEFAULT_DATA_DIR)
    parser.add_argument("--repo-dir", type=common.resolve_path, default=DEFAULT_REPO)
    parser.add_argument("--output-dir", type=common.resolve_path, default=common.DEFAULT_DATA_DIR)


def write_typed(commits: pd.DataFrame, output_dir: Path) -> None:
    typed = commits.assign(author_date=common.format_utc(commits["author_date"]))
    common.write_metrics(typed, output_dir / "commits_typed.csv", COMMIT_FIELDS)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    add_arguments(parser)
    args = parser.parse_args()
    write_typed(classify_commits(args.data_dir, args.repo_dir), args.output_dir)
