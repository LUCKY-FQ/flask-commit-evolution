"""提交意图的输入信号。只比较产品源码，测试与说明文件单独提供上下文。"""
from __future__ import annotations

import ast
import subprocess
import warnings
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

from .classify import file_kind
from .history import blob_reader, python_changes
from .structure import digest, parse_history


def role(change) -> str:
    """源表中 requirements.txt 也算文档，旧版 testsuite 也可能在包内。"""
    path = change.file_path.lower()
    name = path.split("/")[-1]
    if path.startswith((".github/workflows/", ".circleci/", ".github/dependabot", ".travis")):
        return "ci"
    if name in {"tox.ini", "noxfile.py", "azure-pipelines.yml", ".pre-commit-config.yaml"}:
        return "ci"
    if path.startswith(("requirements/", ".github/")) or name in {
        "pyproject.toml", "setup.py", "setup.cfg", "uv.lock", "pipfile", "pipfile.lock",
        "poetry.lock", "makefile", "manifest.in", "license", "authors", "contributors",
    } or name.startswith(("requirements", ".git", ".flake", ".editor", ".cover", ".pylint")):
        return "chore"
    if name.endswith("_tests.py") or file_kind(change) == "test":
        return "test"
    if name.startswith(("changes", "changelog", "news.")):
        return "notes"
    if path.startswith(("doc/", "docs/")) or change.is_doc_file:
        return "docs"
    if path.startswith(("examples/", "example/")):
        return "example"
    if path.startswith(("scripts/", "tools/")):
        return "tool"
    return "product" if name.endswith(".py") else "asset"


def messages(repo: Path):
    """批量读取提交正文、同一提交的发布说明新增行。只使用当时已有的信息。"""
    def log(*args):
        raw = subprocess.check_output(["git", "-C", str(repo), "log", "--all", "--no-merges",
                                       "--no-ext-diff", "--no-textconv", *args])
        return raw.decode("utf-8", "replace").split("\x1e")[1:]

    bodies = {}
    for record in log("--format=%x1e%H%x00%b"):
        sha, body = record.split("\0", 1)
        bodies[sha] = body.strip()
    notes = {}
    for record in log("--format=%x1e%H", "-p", "-U0", "--", "CHANGES*", "CHANGELOG*", "NEWS*"):
        lines = record.splitlines()
        added = [s[1:] for s in lines[1:] if s.startswith("+") and not s.startswith("+++")]
        # 整卷更新的历史记录往往包含与当次意图无关的旧条目。
        if len(added) <= 12:
            notes[lines[0]] = " ".join(added)
    return bodies, notes


@dataclass
class Shape:
    code: bytes
    docs: bytes
    signatures: dict
    counts: Counter
    calls: Counter
    conditions: Counter
    without_imports: bytes


def shape(source: bytes) -> Shape | None:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", SyntaxWarning)
            warnings.simplefilter("ignore", DeprecationWarning)
            tree, _ = parse_history(source)
    except (SyntaxError, ValueError, RecursionError):
        return None
    signatures, docs, counts, calls = {}, [], Counter(), Counter()
    functions = (ast.FunctionDef, ast.AsyncFunctionDef)

    def declarations(scope, prefix=""):
        doc = ast.get_docstring(scope, clean=False)
        if doc is not None:
            docs.append(doc)
            scope.body.pop(0)
        for node in scope.body:
            if isinstance(node, ast.ClassDef):
                declarations(node, prefix + node.name + ".")
            elif isinstance(node, functions):
                doc = ast.get_docstring(node, clean=False)
                if doc is not None:
                    docs.append(doc)
                    node.body.pop(0)
                if not node.name.startswith("_") or node.name == "__init__":
                    args = node.args
                    params = args.posonlyargs + args.args + args.kwonlyargs
                    signatures.setdefault(prefix + node.name, set()).update(a.arg for a in params)

    declarations(tree)
    conditions = Counter()
    for node in ast.walk(tree):
        if isinstance(node, (ast.If, ast.IfExp, ast.ExceptHandler, ast.Raise, ast.Assert)):
            counts[type(node).__name__] += 1
            if isinstance(node, (ast.If, ast.IfExp, ast.Assert)):
                conditions[digest(ast.dump(node.test))] += 1
        elif isinstance(node, ast.Call):
            fn = node.func
            if isinstance(fn, (ast.Name, ast.Attribute)):
                calls[fn.id if isinstance(fn, ast.Name) else fn.attr] += 1
            if any(isinstance(a, (ast.Name, ast.Attribute)) and
                   (a.id if isinstance(a, ast.Name) else a.attr).endswith("DeprecationWarning")
                   for a in node.args):
                counts["deprecated"] += 1
    parts = [(isinstance(node, (ast.Import, ast.ImportFrom)), digest(ast.dump(node))) for node in tree.body]
    return Shape(digest(repr(parts)), digest(repr(docs)), signatures, counts, calls, conditions,
                 digest(repr([key for is_import, key in parts if not is_import])))


def delta(before, after):
    """跨文件汇总新接口、校验分支和调用替换。对移动的同名接口做抵消。"""
    def pool(items):
        counts, calls, conditions, api = Counter(), Counter(), Counter(), defaultdict(set)
        for snap in items:
            counts.update(snap.counts)
            calls.update(snap.calls)
            conditions.update(snap.conditions)
            for name, args in snap.signatures.items():
                api[name].update(args)
        return counts, calls, conditions, api

    c0, calls0, checks0, sig0 = pool(before)
    c1, calls1, checks1, sig1 = pool(after)
    additions = c1 - c0
    return {
        "new_api": len(sig1.keys() - sig0.keys()),
        "removed_api": len(sig0.keys() - sig1.keys()),
        "extended_api": sum(sig0[n] < sig1[n] for n in sig1.keys() & sig0.keys()),
        "guards": additions["If"] + additions["IfExp"] + additions["Assert"],
        "exceptions": additions["Raise"] + additions["ExceptHandler"],
        "call_replacement": bool(calls0 - calls1 and calls1 - calls0),
        "deprecations": additions["deprecated"],
        "condition_replaced": bool(checks0 - checks1 and checks1 - checks0),
    }


def evidence(repo: Path, commits, changes):
    groups = defaultdict(Counter)
    product = defaultdict(set)
    for file in changes.itertuples(index=False):
        kind = role(file)
        groups[file.commit_hash][kind] += max(1, file.lines_added + file.lines_deleted)
        if kind == "product":
            product[file.commit_hash].add(file.file_path)
    bodies, notes = messages(repo)
    regular = commits.loc[~commits.is_merge, "commit_hash"].tolist()
    targets = [sha for sha in regular if sha in product]
    diffs = python_changes(repo, targets) if targets else {}
    cache = {}
    with blob_reader(repo) as read:
        for sha in regular:
            old, new = [], []
            invalid = moved_path = False
            for path, a, b in diffs.get(sha, ()):
                if path not in product[sha]:
                    continue
                moved_path |= not (a and b)
                for oid, bucket in ((a, old), (b, new)):
                    if not oid:
                        continue
                    if oid not in cache:
                        cache[oid] = shape(read(oid))
                    if cache[oid] is None:
                        invalid = True
                    else:
                        bucket.append(cache[oid])
            complete = bool(old or new) and not invalid
            same = complete and not moved_path and [s.code for s in old] == [s.code for s in new]
            imports = (complete and not moved_path and not same
                       and [s.without_imports for s in old] == [s.without_imports for s in new])
            yield sha, dict(weights=dict(groups[sha]), body=bodies.get(sha, ""),
                            notes=notes.get(sha, ""), valid=complete, same_code=same, imports_only=imports,
                            changed_docs=same and [s.docs for s in old] != [s.docs for s in new],
                            **(delta(old, new) if complete else {}))
