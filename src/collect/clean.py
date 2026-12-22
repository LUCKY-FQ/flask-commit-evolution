"""清洗原始数据：去重、时间与类型标准化、作者归一化，输出契约 CSV。"""
from __future__ import annotations

import argparse
import csv
import hashlib
import sys
from collections import Counter, defaultdict
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from common import (
        AUTHOR_FIELDS,
        COMMIT_FIELDS,
        FILE_CHANGE_FIELDS,
        PROJECT_ROOT,
        RELEASE_FIELDS,
        is_doc_file,
        is_test_file,
        iso_datetime,
        load_yaml,
        parse_date,
        read_csv,
        resolve_path,
        to_utc,
        write_csv,
    )
else:
    from .common import (
        AUTHOR_FIELDS,
        COMMIT_FIELDS,
        FILE_CHANGE_FIELDS,
        PROJECT_ROOT,
        RELEASE_FIELDS,
        is_doc_file,
        is_test_file,
        iso_datetime,
        load_yaml,
        parse_date,
        read_csv,
        resolve_path,
        to_utc,
        write_csv,
    )
from datetime import datetime

DEFAULT_CONFIG = PROJECT_ROOT / "config" / "repos.yaml"
DEFAULT_RAW_DIR = PROJECT_ROOT / "data" / "raw"
DEFAULT_OUT_DIR = PROJECT_ROOT / "data" / "processed"
DEFAULT_ALIASES = PROJECT_ROOT / "config" / "authors_aliases.csv"


def load_aliases(path: Path) -> dict[str, str]:
    """读取作者别名表，忽略注释行与空行；返回 {小写邮箱: 规范姓名}。"""
    if not path.exists():
        return {}
    aliases: dict[str, str] = {}
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        lines = [line for line in fh if line.strip() and not line.lstrip().startswith("#")]
    reader = csv.DictReader(lines)
    for row in reader:
        email = (row.get("author_email") or "").strip().lower()
        name = (row.get("canonical_name") or "").strip()
        if email and name:
            aliases[email] = name
    return aliases


def build_author_identity(commits: list[dict], aliases: dict[str, str]) -> tuple[list[dict], dict[str, str]]:
    """按邮箱归并姓名 → 同规范姓名合并为作者 → 生成稳定 author_id。

    返回 (authors.csv 行, {小写邮箱: author_id})。
    """
    email_names: dict[str, Counter] = defaultdict(Counter)
    for row in commits:
        email = (row.get("author_email") or "").strip().lower()
        name = (row.get("author_name") or "").strip() or email.split("@")[0] or "unknown"
        email_names[email][name] += 1

    email_canonical: dict[str, str] = {}
    for email, counter in email_names.items():
        if email in aliases:
            email_canonical[email] = aliases[email]
        else:
            # 同一邮箱出现多个显示名时，取出现次数最多的（并列取字典序）
            best_count = max(counter.values())
            candidates = sorted(name for name, cnt in counter.items() if cnt == best_count)
            email_canonical[email] = candidates[0]

    groups: dict[str, dict] = {}
    for email, name in email_canonical.items():
        key = name.casefold()
        g = groups.setdefault(key, {"canonical_name": name, "emails": set()})
        g["emails"].add(email)

    email_to_id: dict[str, str] = {}
    author_rows: list[dict] = []
    for key in sorted(groups):
        g = groups[key]
        author_id = "au_" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:10]
        emails = sorted(g["emails"])
        author_rows.append(
            {
                "author_id": author_id,
                "canonical_name": g["canonical_name"],
                "emails": ";".join(emails),
            }
        )
        for email in emails:
            email_to_id[email] = author_id
    return author_rows, email_to_id


def clean_all(raw_dir: Path, out_dir: Path, aliases_path: Path, cfg: dict) -> dict[str, int]:
    start = parse_date(cfg.get("start_date"))
    cutoff = parse_date(cfg.get("data_cutoff"))
    aliases = load_aliases(aliases_path)

    raw_commits = read_csv(raw_dir / "commits_raw.csv")
    raw_changes = read_csv(raw_dir / "file_changes_raw.csv")
    raw_releases = read_csv(raw_dir / "releases_raw.csv")

    # 1) 清洗提交表并按时间窗口过滤
    commit_map: dict[tuple[str, str], dict] = {}
    for row in raw_commits:
        repo = (row.get("repo") or "").strip()
        sha = (row.get("commit_hash") or "").strip().lower()
        if not repo or not sha:
            continue
        try:
            dt = datetime.fromisoformat((row.get("author_date") or "").replace("Z", "+00:00"))
        except ValueError:
            continue
        dt = to_utc(dt)
        day = dt.date()
        if cutoff and day > cutoff:
            continue
        if start and day < start:
            continue
        commit_map[(repo, sha)] = {
            "repo": repo,
            "commit_hash": sha,
            "author_name": (row.get("author_name") or "").strip(),
            "author_email": (row.get("author_email") or "").strip().lower(),
            "author_id": "",
            "author_date": iso_datetime(dt),
            "commit_type": (row.get("commit_type") or "").strip(),
            "lines_added": int(float(row.get("lines_added") or 0)),
            "lines_deleted": int(float(row.get("lines_deleted") or 0)),
            "files_changed": int(float(row.get("files_changed") or 0)),
            "is_merge": str(row.get("is_merge") or "").strip().lower() in {"1", "true", "yes"},
        }

    commits = sorted(commit_map.values(), key=lambda r: (r["author_date"], r["commit_hash"]))
    author_rows, email_to_id = build_author_identity(commits, aliases)
    for row in commits:
        email = row["author_email"].lower()
        row["author_id"] = email_to_id.get(email, "")

    # 2) 清洗文件改动表：只保留有效 commit，去重，补布尔标记
    changes_map: dict[tuple[str, str, str], dict] = {}
    for row in raw_changes:
        repo = (row.get("repo") or "").strip()
        sha = (row.get("commit_hash") or "").strip().lower()
        path = (row.get("file_path") or "").strip()
        if not repo or not sha or not path:
            continue
        if (repo, sha) not in commit_map:
            continue
        ctype = (row.get("change_type") or "M").strip().upper()[:1]
        if ctype not in {"A", "D", "M", "T"}:
            ctype = "M"
        changes_map[(repo, sha, path)] = {
            "repo": repo,
            "commit_hash": sha,
            "file_path": path,
            "change_type": ctype,
            "lines_added": int(float(row.get("lines_added") or 0)),
            "lines_deleted": int(float(row.get("lines_deleted") or 0)),
            "is_test_file": is_test_file(path),
            "is_doc_file": is_doc_file(path),
        }
    file_changes = sorted(
        changes_map.values(), key=lambda r: (r["commit_hash"], r["file_path"])
    )

    # 3) 清洗 releases：去重、按日期排序、只保留截止日之前
    release_map: dict[tuple[str, str], dict] = {}
    for row in raw_releases:
        repo = (row.get("repo") or "").strip()
        tag = (row.get("tag") or "").strip()
        date_str = (row.get("release_date") or "").strip()[:10]
        if not repo or not tag or not date_str:
            continue
        try:
            day = datetime.strptime(date_str, "%Y-%m-%d").date()
        except ValueError:
            continue
        if cutoff and day > cutoff:
            continue
        if start and day < start:
            continue
        release_map[(repo, tag)] = {
            "repo": repo,
            "tag": tag,
            "release_date": date_str,
            "commit_hash": (row.get("commit_hash") or "").strip().lower(),
        }
    releases = sorted(release_map.values(), key=lambda r: (r["release_date"], r["tag"]))

    out_dir.mkdir(parents=True, exist_ok=True)
    counts = {
        "commits": write_csv(out_dir / "commits.csv", COMMIT_FIELDS, commits),
        "file_changes": write_csv(out_dir / "file_changes.csv", FILE_CHANGE_FIELDS, file_changes),
        "releases": write_csv(out_dir / "releases.csv", RELEASE_FIELDS, releases),
        "authors": write_csv(out_dir / "authors.csv", AUTHOR_FIELDS, author_rows),
    }
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="清洗原始提取结果并生成数据契约文件")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG), help="repos.yaml 路径")
    parser.add_argument("--raw-dir", default=str(DEFAULT_RAW_DIR), help="原始仓库目录")
    parser.add_argument("--extracted-dir", default="", help="原始 CSV 目录（默认 raw-dir/extracted）")
    parser.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR), help="processed 输出目录")
    parser.add_argument("--aliases", default=str(DEFAULT_ALIASES), help="作者别名表路径")
    args = parser.parse_args(argv)

    cfg = load_yaml(resolve_path(args.config))
    raw_dir = resolve_path(args.raw_dir)
    extracted_dir = resolve_path(args.extracted_dir) if args.extracted_dir else raw_dir / "extracted"
    counts = clean_all(extracted_dir, resolve_path(args.out_dir), resolve_path(args.aliases), cfg)
    print(f"[clean] 已写出：{counts}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
