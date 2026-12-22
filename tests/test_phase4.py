"""四个核心边界。未安装独立扩展依赖时仍可运行趋势检查。"""
import ast
import json

import pandas as pd
import pytest

from src.analyze import robustness


def test_paired_shares_weight_commits_and_keep_ties():
    rows = pd.DataFrame(dict(_date=pd.to_datetime(["2021-01-01"] * 3 + ["2021-02-01"]),
                             baseline=["other"] * 4, intent=["fix"] * 4, triage=["docs", "fix"] * 2))
    s = robustness.sensitivity(robustness.distributions(rows, "regular"))
    q = s.query("freq == 'quarter' and pair == 'M2-M7'").iloc[0]
    assert (q.n, q.tv, q.fix, q.other, q.second) == (4, 1, .5, -1, "fix|docs")


def test_solver_domains_and_abstention():
    pytest.importorskip("z3")
    from src.analyze.conditions import verify

    def compare(x, y):
        return verify(ast.parse(x, mode="eval").body, ast.parse(y, mode="eval").body)

    assert compare("not (x <= 0 or x >= 100)", "0 < x < 100")["status"] == "equivalent"
    assert compare("x in {'a', None}", "x is None or x == 'a'")["status"] == "equivalent"
    assert json.loads(compare("x > 0", "x >= 0")["witness"]) == {"x": 0}
    assert json.loads(compare("x", "x is not None")["witness"]) == {"x": 0}
    assert compare("isinstance(x, (bool, int))", "isinstance(x, int)")["status"] == "equivalent"
    assert compare("isinstance(x, Custom)", "x")["status"] == "unsupported"
    assert compare("x is None", "x is _sentinel")["status"] == "changed"
    assert compare("x is not None and x in d", "x in d")["status"] == "changed"
    for expr in ("x()", "x[0]", "x > 1.5", "y", "x is None or x > 0"):
        assert compare("x", expr)["status"] == "unsupported"


def test_flow_excludes_nested_and_unreachable_and_flags_moved_guard():
    pytest.importorskip("z3")
    from src.analyze.flow import compare

    old = ast.parse("def f(x):\n def g(): raise Error\n if x: return 1\n return 0\n raise Error").body[0]
    new = ast.parse("def f(x):\n if outer:\n  if x is not None: return 1\n return 0").body[0]
    m, tests = compare(old, new, {})
    assert (m["old_cc"], m["new_cc"], m["old_raises"], m["old_returns"]) == (2, 3, 0, 2)
    assert len(tests) == 1 and tests[0]["context_changed"]


def test_exit_routing_and_path_constraints():
    pytest.importorskip("z3")
    from src.analyze.flow import compare, graph

    def fn(code):
        return ast.parse("def f(x):\n " + code.replace("\n", "\n ")).body[0]

    m = graph(fn("try:\n return x\nfinally:\n cleanup()\nraise Error"))
    assert m["cc"] == 1 and m["raises"] == 0
    old = fn("if x == 'rt': x='r'\nif x != 'r': return 1")
    new = fn("if x not in ('rt','r'): return 1")
    _, (result,) = compare(old, new, {})
    assert result["status"] == "changed" and result["path_status"] == "same"
    _, (result,) = compare(fn("x = lookup()\nif x != 'r': return 1"), new, {})
    assert result["path_status"] == "unknown"
    _, (result,) = compare(fn("if x == 'a': return 1\nelse: return 0"),
                           fn("if x == 'b': return 2\nelse: return 0"), {})
    assert result["pairing"] == "else" and result["path_status"] == "different"


def test_comments_and_closure_binding():
    pytest.importorskip("libcst")
    from src.analyze.concrete import same_ast, renames

    assert same_ast(b"x = 1\n", b"# note\nx = 1\n") == "comments"
    assert same_ast(b"x = 1\n", b"x=1\n") == "whitespace"
    fn = "def f(x):\n y=x\n def g(): return y + z\n return g()"
    old = ast.parse(fn).body[0]
    assert renames(old, ast.parse(fn.replace("y", "a")).body[0]) == "local y -> a"
    assert not renames(old, ast.parse(fn.replace("y", "z")).body[0])
