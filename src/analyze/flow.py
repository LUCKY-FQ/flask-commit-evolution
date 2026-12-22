"""函数内语句级控制流。保留并行分支边，统一出口，只统计入口可达部分。"""
import ast
from collections import Counter, defaultdict

from . import paths
from .conditions import verify


def graph(fn):
    edges = {0: ()}
    kinds = {0: "exit"}

    def block(body, follow, loop=None, exit_to=0):
        for stmt in reversed(body):
            i = len(edges)
            if i > 10000:
                raise ValueError("graph_limit")
            edges[i] = ()
            kinds[i] = stmt
            if isinstance(stmt, ast.If):
                edges[i] = (block(stmt.body, follow, loop, exit_to), block(stmt.orelse, follow, loop, exit_to))
            elif isinstance(stmt, (ast.For, ast.AsyncFor, ast.While)):
                edges[i] = (block(stmt.body, i, (follow, i), exit_to), block(stmt.orelse, follow, loop, exit_to))
            elif isinstance(stmt, (ast.Break, ast.Continue)):
                edges[i] = (loop[isinstance(stmt, ast.Continue)],)
            elif isinstance(stmt, (ast.Return, ast.Raise)):
                edges[i] = (exit_to,)
            elif isinstance(stmt, (ast.With, ast.AsyncWith)):
                edges[i] = (block(stmt.body, follow, loop, exit_to),)
            elif isinstance(stmt, ast.Try):
                # 以离开 try 后的目标区分 finally 副本，避免 return 穿透到后续语句。
                targets = {follow, exit_to, *(loop or ())}
                route = {t: block(stmt.finalbody, t, loop, exit_to) for t in sorted(targets)}
                end, leave = route[follow], route[exit_to]
                inner = tuple(route[t] for t in loop) if loop else None
                # 局部近似：正常通道经过 else，异常通道分别进入各 handler。
                normal = block(stmt.body, block(stmt.orelse, end, inner, leave), inner, leave)
                edges[i] = (normal, *(block(h.body, end, inner, leave) for h in stmt.handlers))
            elif isinstance(stmt, ast.Match) or type(stmt).__name__ == "TryStar":
                raise ValueError(type(stmt).__name__)
            else:
                edges[i] = (follow,)
            follow = i
        return follow

    entry = block(fn.body, 0)
    reached, pending = set(), [entry]
    while pending:
        i = pending.pop()
        if i not in reached:
            reached.add(i)
            pending.extend(edges[i])
    statements = {kinds[i] for i in reached if i}
    count = Counter(type(stmt).__name__ for stmt in statements)
    size = sum(len(edges[i]) for i in reached)
    return dict(nodes=len(reached), edges=size, cc=size - len(reached) + 2,
                branches=count["If"], loops=count["For"] + count["AsyncFor"] + count["While"],
                handlers=sum(len(s.handlers) for s in statements if isinstance(s, ast.Try)),
                returns=count["Return"], raises=count["Raise"])


def guards(fn):
    """按语句种类和完整真分支定位，同时保留外层分支上下文。"""
    out = defaultdict(list)

    def visit(node, context):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            return
        if isinstance(node, (ast.If, ast.While)):
            body = tuple(ast.dump(s) for s in node.body)
            out[type(node), body].append((node, context))
        for field, children in ast.iter_fields(node):
            if isinstance(children, list):
                parent = type(node).__name__, field
                if isinstance(node, (ast.If, ast.While)):
                    parent += (ast.dump(node.test),)
                for child in children:
                    if isinstance(child, (ast.stmt, ast.ExceptHandler, ast.match_case)):
                        visit(child, context + (parent,))

    for stmt in fn.body:
        visit(stmt, ())
    return out


def aligned(left, right):
    """先匹配唯一真分支，再用相同上下文且唯一的非空假分支补充。"""
    used = set()
    for key, group in left.items():
        if len(group) == len(right.get(key, [])) == 1:
            a, b = group[0], right[key][0]
            used.update((a[0], b[0]))
            yield a, b, "body"

    def alternatives(groups):
        index = defaultdict(list)
        for group in groups.values():
            for node, context in group:
                if node.orelse:
                    key = type(node), context, tuple(ast.dump(s) for s in node.orelse)
                    index[key].append((node, context))
        return index

    a, b = alternatives(left), alternatives(right)
    for key, group in a.items():
        if len(group) == len(b.get(key, [])) == 1:
            x, y = group[0], b[key][0]
            if x[0] not in used and y[0] not in used:
                yield x, y, "else"


def preceding_writes(fn, test, names):
    """按源码顺序提示可能影响条件的赋值，不能据此判断路径可达性。"""
    writes = []

    def visit(node):
        if getattr(node, "lineno", 0) >= test.lineno or isinstance(
                node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            return
        if isinstance(node, (ast.Assign, ast.AugAssign, ast.AnnAssign, ast.NamedExpr)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(isinstance(t, ast.Name) and t.id in names for target in targets for t in ast.walk(target)):
                writes.append(ast.unparse(node))
        for child in ast.iter_child_nodes(node):
            visit(child)

    for stmt in fn.body:
        visit(stmt)
    return writes


def compare(old, new, location):
    metrics, tests = dict(location), []
    try:
        a, b = graph(old), graph(new)
        metrics.update(cfg="ok", **{"old_" + k: v for k, v in a.items()},
                       **{"new_" + k: v for k, v in b.items()}, delta_cc=b["cc"] - a["cc"])
    except ValueError as exc:
        metrics.update(cfg="skipped_" + str(exc))
    left, right = guards(old), guards(new)
    paired = Counter()
    for (a_node, cx), (b_node, cy), method in aligned(left, right):
        paired[method] += 1
        x, y = a_node.test, b_node.test
        if ast.dump(x) != ast.dump(y):
            names = {n.id for test in (x, y) for n in ast.walk(test) if isinstance(n, ast.Name)}
            before, after = preceding_writes(old, x, names), preceding_writes(new, y, names)
            result = verify(x, y)
            tests.append(dict(**location, old_line=x.lineno, new_line=y.lineno, pairing=method,
                              context_changed=cx != cy,
                              writes_changed=before != after, old_writes=" | ".join(before),
                              new_writes=" | ".join(after),
                              before=ast.unparse(x), after=ast.unparse(y), **result,
                              **paths.compare(old, new, a_node, b_node, result)))

    def sequence(side):
        return [test for _, test in sorted((node.lineno, ast.dump(node.test))
                                           for group in side.values() for node, _ in group)]

    old_order, new_order = sequence(left), sequence(right)
    metrics["reordered"] = old_order != new_order and Counter(old_order) == Counter(new_order)
    metrics.update(old_guards=sum(map(len, left.values())), new_guards=sum(map(len, right.values())),
                   paired=paired.total(), paired_else=paired["else"], rewritten=len(tests))
    return metrics, tests
