"""M5：按变更对象和维护意图综合判断，保留前四个模型不变。"""
from __future__ import annotations

import re
from collections import Counter

import pandas as pd

from .signals import evidence

# 词组仅表达通用意图，不包含仓库符号、提交编号或样本标签。
DEFECT = (r"\b(?:fix(?:ed|es|ing)?|bugs?|broken|incorrect(?:ly)?|regression|workaround|"
          r"avoid|prevent|crashes?|restore[ds]?|missing|invalid|unexpected|wrong|"
          r"fails?|failure|not working|backwards? compatib\w*|edge case|typo)\b")
REWORK = (r"\b(?:refactor\w*|simplif\w+|rewrit\w+|clean\s?up|reorgani[sz]\w*|"
          r"renam\w*|consolidat\w*|deduplicat\w*|deprecat\w*|delegate\w*|"
          r"mov(?:e|ing|ed)|inline|replac\w+|split|extract|internal\w*|"
          r"instead of|in favou?r of|unused code|rework\w*)\b")
CAPABILITY = (r"\b(?:add(?:s|ed|ing)?|introduc\w+|implement\w*|allow\w*|support\w*|"
              r"enabl\w*|new|provid\w+|expose\w*|optional|customiz\w*|configurable)\b")
MAINTAIN = (r"\b(?:releas(?:e|ing|ed)|bump\w*|packag(?:e|ing)|dependenc\w+|requirement\w*|"
            r"versioning|copyright|pep\s?\d+|lint\w*|style|whitespace|unused imports?|"
            r"reformat\w*|pre-commit|black|flake8|ruff|isort|mypy|formatting)\b")
BEHAVIOR = (r"\b(?:handle\w*|check\w*|correct\w*|ensure|properly|proper|safely|safer|"
            r"make sure|don't|never|do not|fallback|fall back|raise[ds]?|"
            r"only (?:if|when)|no longer|even (?:if|when)|compatib\w*|error\w*)\b")
TEST = r"\b(?:test(?:s|ing|suite|case)?|fixtures?|pytest|coverage)\b"
AUTOMATION = r"\b(?:ci|travis|github.actions|workflows?|tox|appveyor|build matrix)\b"
DOC = r"\b(?:docs?|documentation|docstrings?|explain\w*|clarif\w*|tutorial|readme|spelling)\b"


def decide(subject, previous, info, row):
    """返回标签与判据。得分是证据权重，不是概率。"""
    title = subject.casefold().strip()
    context = (info["body"] + "\n" + info["notes"]).casefold()
    w = Counter(info["weights"])
    if not w:
        return previous, "no_changes"
    kinds = set(w) - {"notes"}
    if not kinds:
        return "docs", "release_notes"
    if "product" not in kinds:
        # 自动化配置与依赖清单常共改；运行矩阵和项目依赖应区分。
        if "ci" in kinds and (re.search(AUTOMATION, title) or kinds == {"ci"}
                              or w["ci"] >= sum(w.values()) / 2):
            return "ci", "automation"
        if "test" in kinds and (kinds <= {"test", "docs", "example"} or re.search(TEST, title)):
            return "test", "test_only"
        if kinds <= {"example", "docs"}:
            if "example" in kinds and re.search(DEFECT, title) and w["example"] > w["docs"]:
                return "fix", "example_defect"
            return "docs", "teaching"
        if "chore" in kinds or "tool" in kinds:
            if re.search(DEFECT, title) and not re.search(DOC, title):
                return "fix", "tool_defect"
            if w["docs"] and re.search(DOC, title) and not re.search(MAINTAIN, title):
                return "docs", "guide"
            return "chore", "maintenance"
        return previous, "support_files"

    if re.search(r"^(?:release|start version|bump|prepare release|head is)\b", title):
        return "chore", "release"
    if info["same_code"]:
        if w["test"] and (re.search(TEST, title) or not info["changed_docs"]):
            return "test", "tests_without_product_change"
        if info["changed_docs"] or re.search(DOC, title):
            return "docs", "documentation_only"
        return "chore", "layout_or_comments"
    if not info["valid"]:
        return previous, "parse_unavailable"
    if info["imports_only"]:
        if re.search(DEFECT, title) or re.search(BEHAVIOR, title):
            return "fix", "import_compatibility"
        if re.search(r"\b(remove\w*|unused|sort\w*|lint\w*)\b", title):
            return "chore", "import_cleanup"
        return "refactor", "import_replacement"

    scores = Counter()
    basis = []

    def vote(label, weight, reason):
        scores[label] += weight
        basis.append((label, reason))

    # 先取意图明确的标题，正文与发布说明只作为补强证据。
    for label, pattern, weight in (("fix", DEFECT, 6), ("refactor", REWORK, 5),
                                   ("feat", CAPABILITY, 4), ("chore", MAINTAIN, 5)):
        if re.search(pattern, title):
            vote(label, weight, "title")
        elif re.search(pattern, context):
            vote(label, 2, "context")
    if previous in ("fix", "feat", "refactor", "chore"):
        vote(previous, 1, "prior")
    if re.search(BEHAVIOR, title):
        vote("fix", 3, "behavior")
    if re.search(r"\b(when|unless|if|ensure|respect|even|always|before|after)\b", title):
        vote("fix", 1, "condition")
    if re.search(r"\b(?:regression|fix(?:es|ed)?|broken|incorrect|bug)\b", context):
        vote("fix", 2, "problem_report")

    # 接口扩展、替换与参数校验有不同含义。新接口内的异常检查不单独算修复。
    expansion = info["extended_api"] or (info["new_api"] and not info["removed_api"])
    relocation = row.moved + row.move_candidate + row.rename_candidate
    if relocation and (relocation >= row.added + row.deleted or row.rename_candidate):
        vote("refactor", 6, "relocation")
    if (info["removed_api"] and info["new_api"]) or row.base_changes:
        vote("refactor", 3, "replacement")
    if expansion and not relocation:
        vote("feat", 4, "api_growth")
    if info["deprecations"]:
        vote("refactor", 4, "deprecation")
    if row.signature_changes and not expansion and re.search(r"\b(types?|typing|annotations?)\b", title):
        vote("refactor", 3, "typed_interface")
    if not expansion:
        if info["exceptions"]:
            vote("fix", 4, "exception_path")
        if info["guards"]:
            vote("fix", 2, "guard")
        elif info["condition_replaced"]:
            vote("fix", 2, "changed_condition")
        if w["test"] and row.modified:
            vote("fix", 2, "tested_change")
        if info["call_replacement"]:
            vote("refactor", 2, "call_swap")
        if re.search(r"^(?:use|switch|convert|remove|drop|consolidate|unify|change .+ to)\b", title):
            vote("refactor", 2, "reorganization")
        if row.deleted or (row.added and row.modified):
            vote("refactor", 2, "extraction_or_removal")
        if row.modified > 1 and info["call_replacement"]:
            vote("refactor", 1, "shared_replacement")
        if row.deleted and row.modified and not row.added:
            vote("refactor", 1, "consolidation")
        if row.modified and not (row.added or row.deleted or row.signature_changes):
            vote("fix", 1, "local_edit")
    if re.search(r"\b(?:drop|remove|end)\w* (?:\w+ )?support\b", title):
        vote("chore", 7, "support_policy")
    if re.search(r"\b(?:restore|regain|bring back|recover)\w*\b", title):
        vote("fix", 4, "restore")

    if not scores or max(scores.values()) < 3:
        return previous, "weak_evidence"
    best = max(scores.values())
    tied = [k for k, v in scores.items() if v == best]
    if len(tied) > 1 and previous not in tied:
        return previous, "conflict"
    label = previous if previous in tied else tied[0]
    return label, "+".join(why for k, why in basis if k == label)


def predict(commits, changes, subjects, summary, predictions, repo):
    details = dict(evidence(repo, commits, changes))
    records = []
    for r in predictions.merge(summary, on="commit_hash", validate="one_to_one").itertuples(index=False):
        if r.is_merge:
            label, reason = "other", "merge"
        else:
            label, reason = decide(subjects[r.commit_hash], r.ast, details[r.commit_hash], r)
        records.append((r.commit_hash, label, reason))
    extra = pd.DataFrame(records, columns=["commit_hash", "intent", "intent_rule"])
    return predictions.merge(extra, on="commit_hash", validate="one_to_one")
