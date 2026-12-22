"""M7 在冻结的 M6 上把主意图和复核需求分开。无需访问评价标签。"""
import ast
import re
import warnings
from collections import Counter, defaultdict
from functools import lru_cache

import pandas as pd

from .history import blob_reader, python_changes
from .intent import DEFECT, DOC
from .signals import role
from .structure import digest, parse_history


def profile(source):
    """依次剥离说明和类型注解。保留默认值、装饰器和全部可执行语句。"""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", (SyntaxWarning, DeprecationWarning))
        tree, _ = parse_history(source)
    full = digest(ast.dump(tree))
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if ast.get_docstring(node, clean=False) is not None:
                node.body.pop(0)
    code = digest(ast.dump(tree))
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            node.returns = None
        elif isinstance(node, ast.arg):
            node.annotation = None
        elif isinstance(node, ast.AnnAssign):
            node.annotation = None
    return full, code, digest(ast.dump(tree))


def syntax(repo, paths):
    if not paths:
        return
    with blob_reader(repo) as read:
        @lru_cache(maxsize=256)
        def load(oid):
            return profile(read(oid))

        for h, files in python_changes(repo, list(paths)).items():
            same = [True] * 3
            seen = set()
            for path, a, b in files:
                if path not in paths[h] or not a or not b:
                    continue
                try:
                    for i, (x, y) in enumerate(zip(load(a), load(b))):
                        same[i] &= x == y
                    seen.add(path)
                except (SyntaxError, ValueError, RecursionError):
                    break
            if seen == paths[h] and any(same):
                yield h, ("layout", "docstring", "annotations")[same.index(True)]


def classify(subject, weights, paths, change, row):
    title = re.sub(r"\[(?:ci skip|skip ci)\]", "", subject.casefold()).strip()
    w = weights
    product = bool(w["product"])
    if row.rule in {"release_policy", "style_or_metadata", "import_cleanup", "binding_rename",
                    "mixed_history", "tool_capability"}:
        return row.reliable, "keep"
    if change == "annotations" and not re.search(DEFECT + r"|\b(?:allow|accept|support)\w*\b", title):
        return "refactor", "annotations_only"
    if change == "docstring" and not re.search(r"\b(?:warning|release|version|copyright)\b", title):
        return "docs", "docstring_only"
    if re.search(r"\b(?:typos?|miss?pell\w*|wording|grammar)\b", title) and not w["test"]:
        return "docs", "wording"
    if re.match(r"^(?:released?\b|version \d|prepare (?:for )?release)", title):
        return "chore", "release"
    if w["docs"] + w["notes"] > 4 * (w.total() - w["docs"] - w["notes"]) and (
            re.search(DOC + r"|\b(?:chapter|changelog|guide)\b", title) or w["notes"] == w.total()):
        return "docs", "guide_focus"
    if not product:
        pipeline = any(p.startswith((".github/workflows/", ".azure-pipelines", ".circleci/", ".travis"))
                       or p == "azure-pipelines.yml" for p in paths)
        if pipeline and (w["ci"] + w["asset"] >= w.total() / 2
                         or re.search(r"\b(?:jobs?|pipeline\w*|matrix|actions|workflow\w*)\b", title)):
            return "ci", "automation_file"
        if ("makefile" in paths or "run-tests.py" in paths) and re.search(
                r"\b(?:build|make|targets?|upload\w*|shebang|automatic\w*|deploy\w*)\b", title):
            return "ci", "task_runner"
        if w["ci"] and re.search(r"\b(?:pipeline\w*|targets?|matrix|build|jobs?|tox)\b", title):
            return "ci", "automation_target"
        if w["tool"] and re.search(r"\b(?:logic|script|rewrite|refactor|convert)\b", title):
            if title.startswith("add"):
                return "feat", "tool_extension"
            if not re.search(DEFECT, title):
                return "refactor", "tool_rework"
        if w["test"] and re.search(r"\b(?:tests?|uts?|fixtures?|pytest)\b", title):
            return "test", "test_scope"
        if w["chore"] and re.search(r"\b(?:mypy|lint|checks?|pipeline)\b", title):
            return "ci", "check_config"
        if row.rule == "support_files" and all(p.startswith(".") for p in paths):
            return "chore", "project_config"
    if product and change not in {"layout", "docstring"}:
        if re.match(r"^(?:refactor\w*|reorgani[sz]\w*|simplif\w*|rewrite|extract\w*)\b", title):
            return "refactor", "explicit_rework"
        if re.match(r"^(?:remove[ds]?|drop\w*|eliminate\w*)\b", title) and re.search(
                r"\b(?:unused|unnecessary|redundant|dead|helper|variable|constructor|code)\b", title):
            return "refactor", "internal_removal"
        if re.search(r"\b(?:restore\w*|compatib\w*|consistently|deterministic\w*|only .+ if)\b", title):
            return "fix", "behavior_contract"
        if re.match(r"^(?:fix(?:es|ed)?\b|(?:ensure|prevent|avoid)\b)", title):
            return "fix", "explicit_defect"
        if re.match(r"^(?:accept\w*|allow\w*|introduc\w*|enable\w*|add\w* support)\b", title):
            return "feat", "explicit_growth"
    if row.reliable == "other" and row.without_reject != "other":
        if row.rule.startswith("conflict") and re.search(r"(?:\band\b|[;+])\s*(?:fix|add|refactor|implement)", title):
            return "other", "mixed"
        return row.without_reject, "review_candidate"
    return row.reliable, "keep"


def predict(repo, changes, subjects, predictions):
    regular = set(predictions.loc[~predictions.is_merge, "commit_hash"])
    weights, paths = defaultdict(Counter), defaultdict(set)
    sources, product = defaultdict(set), defaultdict(set)
    for f in changes.itertuples(index=False):
        h = f.commit_hash
        if h not in regular:
            continue
        kind = role(f)
        weights[h][kind] += max(1, f.lines_added + f.lines_deleted)
        paths[h].add(f.file_path.lower())
        if kind in {"product", "tool", "test"} and f.file_path.endswith(".py"):
            sources[h].add(f.file_path)
        if kind == "product":
            product[h].add(f.file_path)
    # 产品函数有类型变化时，不让配套测试的改动遮盖产品侧的语法类别。
    sources.update(product)
    kinds = dict(syntax(repo, sources))
    records = []
    for r in predictions.itertuples(index=False):
        h = r.commit_hash
        kind = kinds.get(h, "")
        if r.is_merge:
            records.append(("other", "merge", False, ""))
            continue
        label, reason = classify(subjects[h], weights[h], paths[h], kind, r)
        review = label == "other" or r.abstain or (r.second != "" and r.margin <= 2)
        records.append((label, reason, review, kind))
    return predictions.assign(**pd.DataFrame(records, columns=["triage", "triage_rule", "review", "syntax"]))
