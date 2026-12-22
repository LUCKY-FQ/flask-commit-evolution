"""从本地 Git 仓库批量提取提交、文件改动与版本 tag 原始数据。"""
from __future__ import annotations

import argparse
import subprocess
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from common import (
        COMMIT_FIELDS,
        FILE_CHANGE_FIELDS,
        PROJECT_ROOT,
        RELEASE_FIELDS,
        in_window,
        iso_datetime,
        load_yaml,
        parse_date,
        resolve_path,
        to_utc,
        write_csv,
    )
else:
    from .common import (
        COMMIT_FIELDS,
        FILE_CHANGE_FIELDS,
        PROJECT_ROOT,
        RELEASE_FIELDS,
        in_window,
        iso_datetime,
        load_yaml,
        parse_date,
        resolve_path,
        to_utc,
        write_csv,
    )
from git import Repo

DEFAULT_CONFIG = PROJECT_ROOT / "config" / "repos.yaml"
DEFAULT_RAW_DIR = PROJECT_ROOT / "data" / "raw"
DEFAULT_OUT_DIR = DEFAULT_RAW_DIR / "extracted"

RECORD_SEP = "\x1e"
FIELD_SEP = "\x1f"


def _git_log(repo_path: Path, rev: str, args: list[str]) -> str:
    cmd = [
        "git",
        "-c",
        "core.quotepath=false",
        "-C",
        str(repo_path),
        "log",
        rev,
        "--no-renames",
        "--diff-merges=first-parent",
        *args,
    ]
    proc = subprocess.run(cmd, capture_output=True)
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace")
        raise RuntimeError(f"git log 失败：{' '.join(cmd)}\n{err}")
    return proc.stdout.decode("utf-8", errors="replace")


def _collect_commits(repo_path: Path, rev: str, start, cutoff) -> list[dict]:
    """一次 git log 获取提交元数据与 name-status。"""
    text = _git_log(
        repo_path,
        rev,
        ["--pretty=format:%x1e%H%x1f%P%x1f%an%x1f%ae%x1f%aI", "--name-status"],
    )
    commits: list[dict] = []
    for record in text.split(RECORD_SEP):
        record = record.strip("\n")
        if not record:
            continue
        lines = record.splitlines()
        header = lines[0].split(FIELD_SEP)
        if len(header) < 5:
            continue
        sha, parents_raw, author_name, author_email, author_date = header[:5]
        try:
            authored = to_utc(datetime.fromisoformat(author_date.replace("Z", "+00:00")))
        except ValueError:
            continue
        if not in_window(authored, start, cutoff):
            continue
        parents = parents_raw.split() if parents_raw.strip() else []
        commits.append(
            {
                "repo": "",
                "commit_hash": sha.strip().lower(),
                "author_name": author_name.strip(),
                "author_email": author_email.strip().lower(),
                "author_id": "",
                "author_date": iso_datetime(authored),
                "commit_type": "",
                "lines_added": 0,
                "lines_deleted": 0,
                "files_changed": 0,
                "is_merge": len(parents) > 1,
                "_change_types": {},
            }
        )
        for line in lines[1:]:
            line = line.strip("\n")
            if not line or "\t" not in line:
                continue
            parts = line.split("\t")
            status = parts[0].strip().upper()[:1]
            path = parts[-1].strip()
            if not path or status not in {"A", "M", "D", "T"}:
                continue
            commits[-1]["_change_types"][path.replace("\\", "/")] = status
    return commits


def _collect_numstat(repo_path: Path, rev: str, start, cutoff) -> dict[str, list[tuple[str, int, int]]]:
    """一次 git log 获取每个提交的文件增删行数。"""
    text = _git_log(
        repo_path,
        rev,
        ["--pretty=format:%x1e%H", "--numstat"],
    )
    result: dict[str, list[tuple[str, int, int]]] = defaultdict(list)
    for record in text.split(RECORD_SEP):
        record = record.strip("\n")
        if not record:
            continue
        lines = record.splitlines()
        sha = lines[0].strip().lower()
        if not sha:
            continue
        for line in lines[1:]:
            if "\t" not in line:
                continue
            parts = line.split("\t", 2)
            if len(parts) < 3:
                continue
            added_s, deleted_s, path = parts
            path = path.strip().replace("\\", "/")
            if not path:
                continue
            added = 0 if added_s.strip() == "-" else int(added_s or 0)
            deleted = 0 if deleted_s.strip() == "-" else int(deleted_s or 0)
            result[sha].append((path, added, deleted))
    return result


def _collect_releases(repo_path: Path, repo_name: str, start, cutoff) -> list[dict]:
    repo = Repo(repo_path)
    releases: list[dict] = []
    seen_tags: set[str] = set()
    for tag in repo.tags:
        if tag.name in seen_tags:
            continue
        seen_tags.add(tag.name)
        try:
            commit = tag.commit
        except Exception:
            continue
        if tag.tag is not None:
            try:
                tag_dt = datetime.fromtimestamp(tag.tag.tagged_date, tz=timezone.utc)
            except Exception:
                tag_dt = to_utc(commit.committed_datetime)
        else:
            tag_dt = to_utc(commit.committed_datetime)
        if not in_window(tag_dt, start, cutoff):
            continue
        releases.append(
            {
                "repo": repo_name,
                "tag": tag.name,
                "release_date": to_utc(tag_dt).date().isoformat(),
                "commit_hash": commit.hexsha,
            }
        )
    releases.sort(key=lambda r: (r["release_date"], r["tag"]))
    return releases


def extract_repo(repo_path: Path, repo_name: str, branch: str,
                 start, cutoff) -> tuple[list[dict], list[dict], list[dict]]:
    repo = Repo(repo_path)
    try:
        rev = repo.commit(branch).hexsha
    except Exception:
        rev = repo.head.commit.hexsha

    commits = _collect_commits(repo_path, rev, start, cutoff)
    numstat = _collect_numstat(repo_path, rev, start, cutoff)

    file_changes: list[dict] = []
    for row in commits:
        sha = row["commit_hash"]
        change_types = row.pop("_change_types")
        stats = numstat.get(sha, [])
        total_add = 0
        total_del = 0
        for path, added, deleted in stats:
            total_add += added
            total_del += deleted
            ctype = change_types.get(path, "M")
            file_changes.append(
                {
                    "repo": repo_name,
                    "commit_hash": sha,
                    "file_path": path,
                    "change_type": ctype,
                    "lines_added": added,
                    "lines_deleted": deleted,
                    "is_test_file": "",
                    "is_doc_file": "",
                }
            )
        row["repo"] = repo_name
        row["lines_added"] = total_add
        row["lines_deleted"] = total_del
        row["files_changed"] = len(stats) if stats else len(change_types)

    releases = _collect_releases(repo_path, repo_name, start, cutoff)
    commits.sort(key=lambda c: (c["author_date"], c["commit_hash"]))
    file_changes.sort(key=lambda r: (r["commit_hash"], r["file_path"]))
    return commits, file_changes, releases


def extract_all(cfg: dict, raw_dir: Path, out_dir: Path) -> tuple[int, int, int]:
    start = parse_date(cfg.get("start_date"))
    cutoff = parse_date(cfg.get("data_cutoff"))
    all_commits: list[dict] = []
    all_changes: list[dict] = []
    all_releases: list[dict] = []

    for repo_cfg in cfg.get("repositories") or []:
        name = repo_cfg["name"]
        branch = repo_cfg.get("default_branch") or "main"
        repo_path = raw_dir / name
        if not repo_path.exists():
            raise FileNotFoundError(f"未找到本地仓库 {repo_path}，请先运行 clone_repos.py")
        print(f"[extract] 解析 {name}（{branch}，start={start}，cutoff={cutoff}）...")
        commits, changes, releases = extract_repo(repo_path, name, branch, start, cutoff)
        all_commits.extend(commits)
        all_changes.extend(changes)
        all_releases.extend(releases)
        print(f"[extract] {name}: commits={len(commits)}, file_changes={len(changes)}, releases={len(releases)}")

    out_dir.mkdir(parents=True, exist_ok=True)
    n1 = write_csv(out_dir / "commits_raw.csv", COMMIT_FIELDS, all_commits)
    n2 = write_csv(out_dir / "file_changes_raw.csv", FILE_CHANGE_FIELDS, all_changes)
    n3 = write_csv(out_dir / "releases_raw.csv", RELEASE_FIELDS, all_releases)
    return n1, n2, n3


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="提取 commits / file_changes / releases 原始数据")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG), help="repos.yaml 路径")
    parser.add_argument("--raw-dir", default=str(DEFAULT_RAW_DIR), help="克隆仓库所在目录")
    parser.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR), help="原始 CSV 输出目录")
    args = parser.parse_args(argv)

    cfg = load_yaml(resolve_path(args.config))
    c, f, r = extract_all(cfg, resolve_path(args.raw_dir), resolve_path(args.out_dir))
    print(f"[extract] 已写出：commits={c}, file_changes={f}, releases={r} -> {resolve_path(args.out_dir)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
