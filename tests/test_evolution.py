"""只测容易影响研究结论的配对、解析与评价边界。"""
import pandas as pd
import pytest

from src.analyze.ast_changes import compare_files
from src.analyze.evaluate import score
from src.analyze.matching import Located, match_functions
from src.analyze.structure import parse_source


def functions(code, path="m.py"):
    snap = parse_source(code.encode())
    assert not snap.error
    return [Located(path, d) for d in snap.functions]


def test_property_pair_moves_without_collapsing_names():
    code = """class A:
    @property
    def value(self): return self._v
    @value.setter
    def value(self, x): self._v = x
"""
    events = match_functions(functions(code), functions(code.replace("class A", "class B"), "b.py"))
    assert [e.kind for e in events] == ["moved", "moved"]
    assert {e.old.fn.line for e in events} == {3, 5}


def test_docstring_signature_and_async_are_separate():
    old = functions('def f(x): "old"; return x')
    new = functions('def f(x): "new"; return x   # note')
    assert match_functions(old, new)[0].kind == "docstring"
    event, = match_functions(new, functions("async def f(x, *, y=1): return x"))
    assert event.kind == "modified" and event.signature_changed


def test_ambiguous_move_and_trivial_rename_are_not_paired():
    old = functions("def f(): pass")
    duplicates = functions("def f(): pass", "a.py") + functions("def f(): pass", "b.py")
    assert [e.kind for e in match_functions(old, duplicates)] == ["ambiguous_old", "ambiguous_new", "ambiguous_new"]
    assert [e.kind for e in match_functions(old, functions("def g(): pass"))] == ["deleted", "added"]
    code = "def f(x): return abs(x) + 3"
    assert match_functions(functions(code), functions(code.replace("f(", "g(")))[0].kind == "rename_candidate"


def test_legacy_syntax_is_traced_and_bad_revision_is_not_a_deletion():
    good = parse_source(b"def f():\n try: pass\n except ValueError, e:\n  print e\n  raise TypeError, e")
    assert good.legacy_lines == (3, 4, 5)
    bad = parse_source(b"def f(:")
    details, issues = [], []
    stats = compare_files("sha", [("a.py", "x", "y", good, bad)], details, issues)
    assert stats["parse_status"] == "failed" and stats["deleted"] == 0
    assert not details and issues[-1][-1]


def test_identical_functions_need_unique_blob_evidence():
    body = b"def view(): return 'ok'\n"
    a = parse_source(body)
    b = parse_source(body + b"VERSION = 2\n")
    assert a.functions[0].exact == b.functions[0].exact
    files = [("a.py", "1", "", a, parse_source(b"")), ("b.py", "2", "", b, parse_source(b"")),
             ("c.py", "", "2", parse_source(b""), b), ("d.py", "", "1", parse_source(b""), a)]
    details = []
    stats = compare_files("s", files, details, [])
    assert stats["moved"] == stats["blob_disambiguated"] == 2
    assert {(r[2], r[5]) for r in details} == {("a.py", "d.py"), ("b.py", "c.py")}


def test_evaluation_aligns_hashes_rejects_incomplete_labels():
    predictions = pd.DataFrame({"commit_hash": ["a", "b"], "is_merge": False, "baseline": ["fix", "fix"]})
    predictions["title"] = predictions["files"] = predictions.baseline
    predictions["ast"] = ["fix", "feat"]
    truth = pd.DataFrame({"commit_hash": ["b", "a"], "review_type": ["feat", "fix"]})
    result = score(predictions, truth, ["a", "b"])["scores"].set_index("model")
    assert result.loc["baseline", "accuracy"] == 0.5
    assert result.loc["ast", "wins"] == 1 and result.loc["ast", "macro_f1"] == 0.25
    with pytest.raises(ValueError):
        score(predictions, truth.iloc[:1], ["a", "b"])
    with pytest.raises(ValueError):
        score(predictions, truth.assign(review_type=""), ["a", "b"])
