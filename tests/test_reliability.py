"""只覆盖 M6 的核心边界，全部使用合成源码。"""
from types import SimpleNamespace

from src.analyze.edits import compare, snapshot, statements
from src.analyze.reliability import decide
from src.analyze.signals import delta
from src.analyze.triage import profile


def test_binding_rename_requires_whole_function_and_no_capture():
    old = snapshot(b"def f(x=1):\n y = x + z\n return obj.y + y")
    new = snapshot(b"def f(a=1):\n b = a + z\n return obj.y + b")
    result = compare([("product", old, new)])
    assert (result["param_rename"], result["local_rename"], result["rename_only"]) == (1, 1, 1)
    changed = snapshot(b"def f(a=2):\n b = a + z\n return obj.y + b")
    result = compare([("product", old, changed)])
    assert result["default_change"] and not result["rename_only"]
    captured = snapshot(b"def f(z=1):\n y = z + z\n return obj.y + y")
    assert not compare([("product", old, captured)])["rename_only"]


def test_statement_order_and_test_link():
    a = snapshot(b"def f():\n a()\n b()\n return 1")
    b = snapshot(b"def f():\n b()\n a()\n return 2")
    diff = statements(a[0]["f"].body, b[0]["f"].body)
    assert diff["reorder"] == diff["update"] == 1 and not diff["insert"] + diff["delete"]
    test = snapshot(b"def test_output():\n assert f() == 2")
    r = compare([("product", a, b), ("test", snapshot(b""), test)])
    assert r["linked_tests"] == r["return_change"] == 1
    assert not compare([("product", a, b), ("test", test, test)])["linked_tests"]


def test_ablation_recomputes_decision_and_keeps_conflict():
    row = SimpleNamespace(moved=2, move_candidate=0, rename_candidate=0, deleted=0,
                          base_changes=0, added=0, modified=1)
    info = dict(valid=True, weights={"product": 3}, same_code=False, imports_only=False,
                body="", notes="", **delta([], []))
    args = info, compare([]), row
    assert decide("Allow custom inputs", *args)[0] == "feat"
    assert decide("Allow custom inputs", *args, omit="title")[0] == "refactor"
    assert decide("Do not allow invalid inputs", *args)[0] == "fix"
    conflict = decide("Support custom inputs and fix parsing", *args)
    assert conflict[0] == "other" and conflict[-1] and conflict[2] == "fix"
    assert decide("Support custom inputs and fix parsing", *args, omit="reject")[0] == "feat"


def test_annotation_profile_preserves_defaults_and_runtime_values():
    plain = profile(b"def f(x=1): return x")
    typed = profile(b"def f(x: int=1) -> int: return x")
    assert plain[1] != typed[1] and plain[2] == typed[2]
    assert profile(b"def f(x: int=2): return x")[2] != plain[2]
