"""同一批提交上的嵌套消融实验。保留首版结果以及每一级的决策依据。"""
from __future__ import annotations

import re
from collections import Counter, defaultdict

import pandas as pd

from .classify import classify, file_kind

MODELS = ("title", "baseline", "files", "ast")
SUPPORT = {"docs", "test", "chore", "ci"}
CUES = {
    "test": r"\b(tests?|testsuite|testing|pytest|unittest|fixtures?)\b",
    "docs": r"\b(docs?|documentation|tutorial|changelog|readme|examples?|clarify)\b",
    "chore": r"\b(packaging|metadata|version|requirements|license|copyright|formatting|lint)\b",
    "ci": r"\b(workflows?|travis|ci|github.actions)\b",
}


def by_files(title, base, weights):
    """仅为未定类提交补充证据。每文件至少一票，其余按实际变更行数计算。"""
    if base != "other":
        return base, "baseline"
    if not weights:
        return base, "no_files"
    present = set(weights)
    if "test" in present and re.match(r"^(tests? (pass|fail)|testing )", title):
        return "test", "test_outcome"
    if "source" not in present:
        votes = [k for k in CUES if k in present and re.search(CUES[k], title)]
        if len(votes) == 1:
            return votes[0], "support_title"
    kind, size = weights.most_common(1)[0]
    if kind in SUPPORT and size >= 0.8 * weights.total() and re.search(CUES[kind], title):
        return kind, "dominant_path"
    if re.search(r"\b(whitespace|reformat|lint|copyright|isort|ruff|code style|metadata)\b|^head is \d", title):
        return "chore", "format_or_version"
    if re.search(r"\b(resolves?|workaround|regressions?|missing|broken|crash|fails? on|wrong)\b", title):
        return "fix", "defect_cue"
    if re.search(r"\b(cleanups?|unused imports?|deduplicate|reorganize|extract common|drop.+compat)\b", title):
        return "refactor", "maintenance_cue"
    return base, "insufficient"


def by_ast(title, label, weights, row):
    """只使用完整解析结果。迁移与功能开发并存时，不把有迁移当作充分条件。"""
    if row.parse_status not in {"native", "legacy"}:
        return label, row.parse_status
    if "source" not in weights or label in SUPPORT:
        return label, "keep_support"
    if row.unchanged_ast_files == row.python_files:
        if row.docstring or re.search(r"\b(doc|docs|documentation|docstrings?)\b", title):
            return "docs", "doc_without_code_change"
        if label == "other" and re.search(r"\b(spaces?|indent|indentation|format|line breaks?)\b", title):
            return "chore", "layout_only"
        return label, "no_structural_signal"
    if label != "other":
        return label, "keep_intent"
    if (row.moved >= 2 and row.moved > row.added + row.deleted + row.modified
            and not re.search(r"\b(tests?|testing|examples?)\b", title)):
        return "refactor", "dominant_exact_moves"
    if row.rename_candidate and not (row.added or row.deleted) and re.search(r"\b(name|rename|internal)\b", title):
        return "refactor", "renamed_body"
    if row.base_changes and re.search(r"\b(base|mixin|inherit|scaffold)\b", title):
        return "refactor", "inheritance"
    if row.added and not row.deleted and re.search(
        r"\b(implementing|introducing|new|now available|newly|configurable|now supports?)\b", title
    ):
        return "feat", "new_definition"
    return label, "insufficient"


def compare_models(commits, changes, subjects, summary):
    weights = defaultdict(Counter)
    for file in changes.itertuples(index=False):
        weights[file.commit_hash][file_kind(file)] += max(1, file.lines_added + file.lines_deleted)
    result = []
    merged = commits.merge(summary, on="commit_hash", validate="one_to_one")
    if len(merged) != len(commits):
        raise ValueError("有提交缺少 AST 分析结果")
    for row in merged.itertuples(index=False):
        sha = row.commit_hash
        title = subjects[sha].strip().lower()
        base = row.commit_type
        text = classify(title, set(), row.is_merge)
        if row.is_merge:
            files = enhanced = "other"
            why = evidence = "merge"
        else:
            files, why = by_files(title, base, weights[sha])
            enhanced, evidence = by_ast(title, files, weights[sha], row)
        result.append((sha, row.is_merge, text, base, files, enhanced, why, evidence))
    return pd.DataFrame(result, columns=["commit_hash", "is_merge", *MODELS, "file_rule", "ast_rule"])
