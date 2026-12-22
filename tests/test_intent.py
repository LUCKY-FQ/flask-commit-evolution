"""在合成代码上检查意图特征，不把具体 Flask 提交写进规则和断言。"""
from types import SimpleNamespace

from src.analyze.intent import decide
from src.analyze.signals import delta, shape


def test_guard_replacement_and_api_growth():
    a = shape(b"def f(x):\n if x: return x")
    b = shape(b"def f(x):\n if x is not None: return x\n raise ValueError()")
    c = shape(b"def f(x, *, option=None):\n if x: return x")
    fix = delta([a], [b])
    assert fix["condition_replaced"] and not fix["guards"] and fix["exceptions"] == 1
    assert delta([a], [c])["extended_api"] == 1


def test_same_code_separates_docs_tests_and_layout():
    data = dict(weights={"product": 2}, body="", notes="", valid=True, same_code=True, changed_docs=True)
    assert decide("Add detail", "feat", data, None)[0] == "docs"
    data["changed_docs"] = False
    assert decide("Add detail", "feat", data, None)[0] == "chore"
    data["weights"]["test"] = 8
    assert decide("Additional cases", "feat", data, None)[0] == "test"


def test_decision_does_not_force_weak_signal():
    record = SimpleNamespace(moved=0, move_candidate=0, rename_candidate=0, added=0,
                             deleted=0, modified=1, signature_changes=0, base_changes=0)
    info = dict(weights={"product": 1}, valid=True, same_code=False, imports_only=False,
                body="", notes="", **delta([], []))
    assert decide("Update", "other", info, record)[0] == "other"
    assert decide("Restore compatibility", "feat", info, record)[0] == "fix"
    record.moved = 3
    assert decide("Update", "other", info, record)[0] == "refactor"
