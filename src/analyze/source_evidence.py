"""按 Git blob 复用解析，文件级覆盖全部普通 Python 变更，函数级限产品源码。"""
import ast
import warnings
from collections import Counter
from functools import lru_cache
from itertools import groupby
from typing import NamedTuple

import pandas as pd

from . import concrete, flow, history, robustness
from .edits import FUNCTION
from .signals import role
from .structure import digest, parse_history


class Snapshot(NamedTuple):
    full: bytes
    code: bytes
    imports: bytes
    functions: dict
    legacy: tuple


def snapshot(source):
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", (SyntaxWarning, DeprecationWarning))
            tree, legacy = parse_history(source)
    except (SyntaxError, ValueError, RecursionError):
        return None
    full = digest(ast.dump(tree))
    functions = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, *FUNCTION)) and ast.get_docstring(node, clean=False) is not None:
            node.body.pop(0)

    def collect(scope, prefix):
        for node in scope.body:
            if isinstance(node, ast.ClassDef):
                collect(node, prefix + node.name + ".")
            elif isinstance(node, FUNCTION):
                key = prefix + node.name
                node.fingerprint = digest(ast.dump(node))
                functions[key] = node if key not in functions else None

    collect(tree, "")
    code = digest(ast.dump(tree))
    # 仅重排相邻的顶层导入语句。导入有潜在副作用，单独列出。
    imports = []
    for is_import, group in groupby(tree.body, lambda n: isinstance(n, (ast.Import, ast.ImportFrom))):
        chunk = list(group)
        imports.extend(sorted(chunk, key=ast.dump) if is_import else chunk)
    normalized = code
    if imports != tree.body:
        tree.body = imports
        normalized = digest(ast.dump(tree))
    return Snapshot(full, code, normalized, functions, legacy)


def intact(fn, legacy):
    start = min([fn.lineno, *(d.lineno for d in fn.decorator_list)])
    return not any(start <= line <= fn.end_lineno for line in legacy)


def extract(repo, regular, changes):
    paths = {(f.commit_hash, f.file_path): f for f in changes.itertuples()
             if f.file_path.endswith(".py") and f.commit_hash in regular}
    selected = {sha for sha, _ in paths}
    diffs = history.python_changes(repo, [sha for sha in regular if sha in selected])
    if Counter((sha, path) for sha, files in diffs.items() for path, _, _ in files) != Counter(paths.keys()):
        raise ValueError("Git 与采集表的 Python 文件变更不匹配")
    files, functions, conditions = [], [], []
    with history.blob_reader(repo) as read:
        @lru_cache(maxsize=96)
        def load(oid):
            return snapshot(read(oid))

        for i, (sha, diff) in enumerate(diffs.items(), 1):
            if i % 500 == 0:
                print(f"Python 提交 {i}/{len(diffs)}", flush=True)
            for path, old, new in diff:
                change = paths[sha, path]
                product = role(change) == "product"
                record = dict(commit_hash=sha, path=path, role=role(change),
                              churn=change.lines_added + change.lines_deleted)
                files.append(record)
                if not old or not new:
                    record["kind"] = "added" if new else "deleted"
                    continue
                a, b = load(old), load(new)
                if not a or not b:
                    record["kind"] = "parse_failed"
                    continue
                if a.legacy or b.legacy:
                    record["kind"] = "legacy"
                elif a.full == b.full:
                    record["kind"] = "mode" if old == new else concrete.same_ast(read(old), read(new))
                elif a.code == b.code:
                    record["kind"] = "docstring"
                elif a.imports == b.imports:
                    record["kind"] = "import_order"
                else:
                    record["kind"] = "code"
                if not product or a.code == b.code:
                    continue
                for key in sorted(a.functions.keys() & b.functions.keys()):
                    left, right = a.functions[key], b.functions[key]
                    if not left or not right or left.fingerprint == right.fingerprint:
                        continue
                    if not intact(left, a.legacy) or not intact(right, b.legacy):
                        continue
                    loc = dict(commit_hash=sha, path=path, function=key)
                    metrics, tests = flow.compare(left, right, loc)
                    metrics.update(old_def=left.lineno, new_def=right.lineno,
                                   renames=concrete.renames(left, right))
                    functions.append(metrics)
                    conditions.extend(tests)
    return pd.DataFrame(files), pd.DataFrame(functions), pd.DataFrame(conditions).fillna("")


def summarize(rows, changes, files, functions, conditions):
    """以提交为分母保留零命中项。证据只影响复核顺序，标签保持冻结。"""
    regular = rows.loc[~rows.is_merge].set_index("commit_hash")
    info = regular[["baseline", "intent", "triage", "review"]].copy()
    info["month"] = regular["_date"].dt.strftime("%Y-%m")
    info["era"] = robustness.periods(regular["_date"])["era"]
    by_file = files.groupby("commit_hash")
    info["py_files"] = by_file.size()
    info["py_churn"] = by_file.churn.sum()
    info["python_only"] = info.py_files.eq(changes.groupby("commit_hash").size().reindex(info.index))
    layout = {"whitespace", "spelling", "comments_and_layout", "comments"}

    def category(values):
        kinds = set(values)
        if len(kinds) == 1:
            return next(iter(kinds))
        if kinds <= layout:
            return "mixed_layout"
        if kinds <= layout | {"docstring"}:
            return "mixed_docs"
        return "mixed"

    info["py_kind"] = by_file.kind.agg(category).reindex(info.index, fill_value="no_python")
    ok = functions.loc[functions.cfg == "ok"]
    shifted = (ok.new_returns != ok.old_returns) | (ok.new_raises != ok.old_raises)
    signals = {
        "functions": functions, "cfg": ok, "cc_up": ok.loc[ok.delta_cc > 0],
        "cc_down": ok.loc[ok.delta_cc < 0], "exits": ok.loc[shifted],
        "renames": functions.loc[functions.renames.ne("")],
        "equivalent": conditions.loc[conditions.status == "equivalent"],
        "changed": conditions.loc[conditions.status == "changed"],
        "path_same": conditions.loc[conditions.path_status == "same"],
        "rewritten": conditions,
    }
    for name, frame in signals.items():
        info[name] = frame.groupby("commit_hash").size()
    for col in ["py_files", "py_churn", *signals]:
        info[col] = info[col].fillna(0).astype(int)
    # 定向复核不同证据与主标签的张力，不假定任何一方是金标准。
    surface = info.py_kind.isin(layout | {"docstring", "mixed_layout", "mixed_docs"})
    flags = pd.DataFrame({
        "surface": info.python_only & surface & info.triage.isin(["feat", "fix", "refactor"]),
        "binding": info.renames.gt(0) & info.triage.isin(["feat", "fix"]),
        "flow": info.exits.gt(0) & info.triage.eq("refactor"),
        "guard": info.changed.gt(info.path_same) & info.triage.eq("refactor"),
    })
    info["extra_checks"] = flags.apply(lambda r: "|".join(r.index[r]), axis=1)
    ablation = []
    for omit in ["none", *flags, "all"]:
        mask = info.review.copy()
        if omit != "all":
            mask |= flags.drop(columns=[omit], errors="ignore").any(axis=1)
        kept = info.loc[~mask]
        shares = pd.crosstab(kept.era, kept.triage, normalize="index")
        delta = shares.loc[robustness.ERAS[-1]] - shares.loc[robustness.ERAS[0]]
        ablation.append(dict(omit=omit, review=mask.sum(), extra=(mask & ~info.review).sum(),
                             kept=len(kept), **delta.reindex(robustness.TYPES, fill_value=0)))
    by_type = ok.join(info.triage, on="commit_hash").groupby("triage")
    flow_summary = by_type.agg(commits=("commit_hash", "nunique"), functions=("cfg", "size"),
                               lower=("delta_cc", lambda s: (s < 0).sum()),
                               same=("delta_cc", lambda s: (s == 0).sum()),
                               higher=("delta_cc", lambda s: (s > 0).sum()))
    return dict(evidence=info.reset_index(), review_ablation=pd.DataFrame(ablation),
                flow_by_type=flow_summary.reset_index())


def analyze(repo, rows, changes):
    regular = rows.loc[~rows.is_merge].set_index("commit_hash")
    files, functions, conditions = extract(repo, regular.index, changes)
    return dict(files=files, functions=functions, conditions=conditions,
                **summarize(rows, changes, files, functions, conditions))
