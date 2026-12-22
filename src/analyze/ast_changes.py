"""比较 Python 文件快照，并将迁移证据和解析质量写入独立表。"""
from __future__ import annotations

from collections import Counter
from pathlib import Path

import pandas as pd

from .history import blob_reader, python_changes
from .matching import Located, match_functions
from .structure import Snapshot, parse_source

EVENTS = ("added", "deleted", "modified", "docstring", "moved", "move_candidate",
          "rename_candidate", "ambiguous_old", "ambiguous_new")
DETAIL = ["commit_hash", "kind", "old_path", "old_name", "old_line", "new_path",
          "new_name", "new_line", "signature_changed", "similarity", "blob_disambiguated"]
PROBLEMS = ["commit_hash", "path", "side", "blob", "legacy_lines", "error"]


def describe(loc):
    return (loc.path, loc.fn.qualname, loc.fn.line) if loc else ("", "", "")


def compare_files(sha, files, details, diagnostics):
    """解析不完整时跳过整次提交的配对，防止一侧缺失产生虚假的新增或删除。"""
    before, after, bases = [], [], []
    unchanged = legacy = failures = 0
    for path, old, new, a, b in files:
        for side, oid, snap in (("before", old, a), ("after", new, b)):
            if snap.error or snap.legacy_lines:
                diagnostics.append((sha, path, side, oid, ",".join(map(str, snap.legacy_lines)), snap.error))
                failures += bool(snap.error)
                legacy += bool(snap.legacy_lines)
        if a.error or b.error:
            continue
        unchanged += a.structure == b.structure
        left, right = dict(a.bases), dict(b.bases)
        for name in sorted(left.keys() & right.keys()):
            if left[name] != right[name]:
                bases.append((sha, "bases", path, name, "", path, name, "", "", "", False))
        before.extend(Located(path, fn) for fn in a.functions)
        after.extend(Located(path, fn) for fn in b.functions)

    if failures:
        bases.clear()
    details.extend(bases)
    removed = Counter(x for _, x, y, _, _ in files if x and not y)
    added = Counter(y for _, x, y, _, _ in files if y and not x)
    destinations = {y: path for path, x, y, _, _ in files if not x and added[y] == 1}
    relocated = {path: destinations[x] for path, x, y, _, _ in files
                 if not y and removed[x] == 1 and x in destinations and not failures}
    events = [] if failures else match_functions(before, after, relocated)
    counts = Counter(e.kind for e in events)
    for event in events:
        details.append((sha, event.kind, *describe(event.old), *describe(event.new),
                        event.signature_changed, event.similarity, event.blob_disambiguated))
    return {
        "commit_hash": sha, "python_files": len(files),
        "parse_status": ("failed" if failures else "legacy" if legacy else "native" if files else "no_python"),
        "unchanged_ast_files": unchanged, "base_changes": len(bases),
        "signature_changes": sum(e.signature_changed for e in events),
        "relocated_files": len(relocated),
        "relocated_defs": sum(item.path in relocated for item in before),
        "blob_disambiguated": sum(e.blob_disambiguated for e in events),
        **{k: counts[k] for k in EVENTS},
    }


def analyze(commits: pd.DataFrame, changes: pd.DataFrame, repo: Path):
    """检查采集与 Git 变更路径一致性，每个 blob 只解析一次，最后一次引用后释放。"""
    hashes = commits["commit_hash"].tolist()
    diffs = python_changes(repo, hashes)
    expected = changes.loc[changes.file_path.str.endswith(".py"), ["commit_hash", "file_path"]]
    paths = Counter((h, path) for h, rows in diffs.items() for path, _, _ in rows)
    if paths != Counter(expected.itertuples(index=False, name=None)):
        raise ValueError("Git 与 file_changes.csv 中 Python 文件变更不一致，请核对输入和历史完整性")

    remaining = Counter(oid for rows in diffs.values() for _, old, new in rows for oid in (old, new) if oid)
    stats = {"blob_reads": sum(remaining.values()), "unique_blobs": len(remaining),
             "peak_cached": 0, "legacy_blobs": 0, "failed_blobs": 0}
    cache = {}
    summaries, details, diagnostics = [], [], []
    with blob_reader(repo) as read:
        def snapshot(oid):
            if not oid:
                return Snapshot()
            if oid not in cache:
                parsed = cache[oid] = parse_source(read(oid))
                stats["legacy_blobs"] += bool(parsed.legacy_lines)
                stats["failed_blobs"] += bool(parsed.error)
                stats["peak_cached"] = max(stats["peak_cached"], len(cache))
            remaining[oid] -= 1
            return cache[oid] if remaining[oid] else cache.pop(oid)

        for sha in hashes:
            files = [(path, x, y, snapshot(x), snapshot(y)) for path, x, y in diffs[sha]]
            summaries.append(compare_files(sha, files, details, diagnostics))

    return (pd.DataFrame(summaries), pd.DataFrame(details, columns=DETAIL),
            pd.DataFrame(diagnostics, columns=PROBLEMS), stats)
