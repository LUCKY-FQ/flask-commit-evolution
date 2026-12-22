"""M6 独立打分。每次消融只屏蔽一个输入组，不读取任何历史预测。"""
import re
from collections import Counter

from . import intent

GROUPS = ("title", "body", "notes", "paths", "code", "structure", "api", "guards", "exceptions",
          "calls", "edits", "link", "reject")
GROWTH = (r"\b(?:allow\w*|introduc\w*|enabl\w*|implement(?:s|ed|ing)?|support\w*|extend\w*|extensible|"
          r"expose\w*|configurable|customiz\w*|auto[- ]?detect\w*|new feature|now available)\b")
POLICY = r"\b(?:drop|remove|end)\w* (?:\w+ )?support\b|^support (?:for )?python \d"
RELEASE = r"^(?:release|start version|bump|prepare release|head is|set release date)\b"
STYLE = r"\b(?:lint\w*|pyflakes|pep\s?\d+|whitespace|spaces?|reformat\w*|copyright|license|pre-commit)\b"
DOCUMENT = rf"{intent.DOC}|\b(?:comments?|backticks?|discussion|typos?)\b"


def decide(subject, info, edits, row, omit=None):
    """返回主类、理由、备选意图、分差和是否拒判。分差不代表概率。"""
    title = "" if omit == "title" else subject.strip().casefold()
    context = "\n".join(info[key] for key in ("body", "notes") if omit != key).casefold()
    w = Counter(info["weights"]) if omit != "paths" else Counter()
    kinds = set(w) - {"notes"}
    structure = omit != "structure"
    api = omit != "api"
    fine = omit not in {"code", "edits"}
    valid = omit != "code" and info["valid"]

    def fixed(label, rule):
        return label, rule, "", 0, label == "other"

    if "product" not in kinds and w["ci"] and (re.search(intent.AUTOMATION + r"|\bazure\b", title)
                    or title.startswith("bump ") and not w["chore"]):
        return fixed("ci", "automation")
    if re.search(RELEASE, title) or re.search(POLICY, title) or re.search(
            r"\b(?:declare support for python|package metadata)\b|\.dev\b.*version", title):
        return fixed("chore", "release_policy")
    if re.search(r"^(?:revert .?merge\b|merged? (?:in |from |branch )|miscellaneous changes)", title):
        return fixed("other", "mixed_history")
    if (kinds - {"docs"} and re.search(STYLE, title) and not re.search(r"\bworkflows?\b", title)
            and not re.search(r"\b(?:error|bug|crash)\b", title)):
        return fixed("chore", "style_or_metadata")
    if w and "product" not in kinds:
        if re.search(intent.AUTOMATION + r"|\bmakefile\b", title) and (
                w["ci"] or w["chore"] or w["asset"]):
            return fixed("ci", "automation")
        if w["docs"] > 4 * (w.total() - w["docs"]) and not re.search(intent.MAINTAIN, title):
            if re.search(r"\bfix\w* (?:build|issue|error)\b", title):
                return fixed("fix", "broken_docs_build")
            return fixed("docs", "dominant_docs")
        if w["example"] > w["docs"] and re.search(r"\b(?:close|correct|repair)\b", title):
            return fixed("fix", "example_correction")
        if kinds == {"test"} and re.search(DOCUMENT, title) and not re.search(intent.TEST, title):
            return fixed("docs", "test_explanation")
        if w["tool"] and re.search(GROWTH, title):
            return fixed("feat", "tool_capability")
        return fixed(*intent.decide(title, "other", info, row))
    if valid and info["same_code"]:
        if re.search(r"\b(?:syntax|runtime|deprecation) ?warning\b", title):
            return fixed("fix", "warning")
        if info["changed_docs"] or re.search(DOCUMENT, title):
            return fixed("docs", "explanation_only")
        return fixed("test", "tests_only") if w["test"] else fixed("chore", "layout")
    if valid and info["imports_only"]:
        if re.search(r"\b(?:metadata|packag\w*|cleanup|unused|unnecessary|sort\w*)\b", title):
            return fixed("chore", "import_cleanup")
        if re.search(intent.DEFECT + r"|\bpython \d", title):
            return fixed("fix", "import_compatibility")
        return fixed("refactor", "import_replacement")
    if valid and fine and edits["rename_only"]:
        return fixed("refactor", "binding_rename")
    if w["docs"] > 2 * w["product"] and not w["test"] and re.search(intent.DOC, title):
        return fixed("docs", "documentation_focus")

    scores, reasons = Counter(), []

    def vote(label, weight, why):
        scores[label] += weight
        reasons.append((label, why))

    # 明确的用户能力和缺陷描述优先于移动、提取等实现手段。
    negated = re.search(r"\b(?:not|never|no longer|don't|doesn't|cannot|can't) (?:allow|support|provide|enable)", title)
    strong = re.search(GROWTH, title) and not negated
    defect = negated or re.search(intent.DEFECT + r"|\b(?:bugfix|re-add|regain|recover\w*)\b", title)
    # “fixes #123”也常用于关闭功能需求，单独出现时降低权重。
    ticket = re.search(r"\b(?:fixes|fixed|fix)\s+#\d+", title)
    if strong:
        vote("feat", 10, "capability")
    elif not negated and re.search(intent.CAPABILITY, title):
        vote("feat", 5 if re.match(r"add\w*\b", title) else 3, "addition")
    if defect:
        vote("fix", 3 if ticket and not title.startswith("fix") else 10, "defect")
    if re.search(intent.BEHAVIOR + r"|\b(?:respect|wait until|disable|correctly|break|works with)\b", title):
        vote("fix", 5, "behavior")
    if re.search(r"\b(?:by default|default (?:value|to)|wait until|works with|compatibility)\b", title):
        vote("fix", 4, "contract")
    if re.search(intent.REWORK + r"|\b(?:reimplement\w*|faster|optimi[sz]\w*|unify)\b", title):
        vote("refactor", 6, "rework")
    elif re.search(r"^(?:use|switch|convert|remove|drop|change .+ to)\b", title):
        vote("refactor", 3, "replacement")
    if re.search(intent.MAINTAIN + r"|\b(?:metadata|\.dev)\b", title):
        vote("chore", 5, "maintenance")
    for label, pattern in (("feat", GROWTH), ("fix", intent.DEFECT + "|" + intent.BEHAVIOR),
                           ("refactor", intent.REWORK), ("chore", intent.MAINTAIN)):
        if re.search(pattern, context):
            vote(label, 3, "context")
    if not w:
        for label, pattern in (("docs", DOCUMENT), ("test", intent.TEST), ("ci", intent.AUTOMATION)):
            if re.search(pattern, title):
                vote(label, 5, "title")
    if valid:
        growth = api and (info["extended_api"] or (info["new_api"] and not info["removed_api"]))
        if growth:
            vote("feat", 4, "api_growth")
        elif api and info["removed_api"] and info["new_api"]:
            vote("refactor", 2, "api_swap")
        # 同一重组常同时出现迁移、调用替换与定义增删，结构证据只取最强的一项。
        if structure and (row.moved or row.move_candidate or row.rename_candidate):
            vote("refactor", 4, "relocation")
        elif omit != "calls" and info["call_replacement"]:
            vote("refactor", 3, "call_swap")
        elif structure and (row.deleted or row.base_changes or row.added and row.modified):
            vote("refactor", 2, "reorganization")
        if api and info["deprecations"]:
            vote("refactor", 2, "deprecation")
        if not growth and not strong:
            if omit != "exceptions" and info["exceptions"]:
                vote("fix", 3, "exception")
            if omit != "guards" and (info["guards"] or info["condition_replaced"]):
                vote("fix", 2, "guard")
            if omit != "link" and edits["linked_tests"]:
                vote("fix", 3, "tested_target")
            elif structure and w["test"] and row.modified:
                vote("fix", 1, "co_test")
        if fine:
            if edits["default_change"]:
                vote("fix", 3, "default_value")
            if edits["return_change"] and edits["update"] and not edits["insert"]:
                vote("fix", 2, "return_update")
            if edits["reorder"] and not (edits["insert"] or edits["delete"] or edits["update"]):
                vote("refactor", 3, "reorder")
            if edits["delete"] and edits["insert"] and not edits["return_change"]:
                vote("refactor", 1, "rearrangement")
    if not scores:
        return fixed("other", "no_evidence")
    (label, best), (second, runner) = (scores.most_common(2) + [("", 0)])[:2]
    gap = best - runner
    rule = "+".join(why for key, why in reasons if key == label)
    mixed = re.search(r"(?:\band\b|[;+])\s*(?:fix(?:es)?|add(?:s)?|refactor|implement)\b", title)
    if omit != "reject" and (best < 3 or gap == 0 or (runner >= 6 and gap < 2)
                             or (mixed and runner >= 5 and gap <= 4)):
        reason = "weak" if best < 3 else "conflict"
        return "other", f"{reason}:{label}:{rule}", second, gap, True
    return label, rule, second, gap, False
