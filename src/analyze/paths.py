"""对单个可空字符串参数，从函数入口按字面量分区检查 if 路径。"""
import ast
import json

from .conditions import Unsupported, literal


def check(fn, target, name, value):
    """仅解释无副作用子集。不能确认的路径保留为 unknown，不执行历史模块。"""
    def expr(n):
        if isinstance(n, ast.Name) and n.id == name:
            return value
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.Not):
            return not expr(n.operand)
        if isinstance(n, ast.BoolOp):
            group = all if isinstance(n.op, ast.And) else any
            return group(expr(item) for item in n.values)
        if isinstance(n, ast.Compare) and len(n.ops) == 1:
            left, op, right = expr(n.left), n.ops[0], n.comparators[0]
            if isinstance(op, (ast.In, ast.NotIn)) and isinstance(right, (ast.Set, ast.Tuple, ast.List)):
                return (left in [literal(v) for v in right.elts]) != isinstance(op, ast.NotIn)
            other = literal(right)
            if isinstance(op, (ast.Is, ast.IsNot)) and other is None:
                return (left is None) != isinstance(op, ast.IsNot)
            if isinstance(op, (ast.Eq, ast.NotEq)):
                return (left == other) != isinstance(op, ast.NotEq)
        return literal(n)

    def block(stmts):
        nonlocal value
        for s in stmts:
            if s is target:
                return "true" if expr(s.test) else "false"
            if isinstance(s, ast.If):
                result = block(s.body if expr(s.test) else s.orelse)
                if result is not None:
                    return result
            elif isinstance(s, (ast.Return, ast.Raise)):
                return "bypass"
            elif isinstance(s, ast.Assign) and len(s.targets) == 1 and isinstance(s.targets[0], ast.Name):
                result = literal(s.value)
                if s.targets[0].id == name:
                    if result is not None and not isinstance(result, str):
                        raise Unsupported()
                    value = result
            elif not isinstance(s, ast.Pass):
                raise Unsupported()
        return None

    try:
        return block(fn.body) or "bypass"
    except Unsupported:
        return "unknown"


def compare(old, new, a, b, local):
    if local["status"] != "changed" or not isinstance(a, ast.If):
        return {}
    # 限定为一个形参，拒绝属性、别名、循环、调用和未建模的输入。
    names = {n.id for t in (a.test, b.test) for n in ast.walk(t) if isinstance(n, ast.Name)}
    if len(names) != 1:
        return {}
    name = names.pop()
    if any(name not in {p.arg for p in (*fn.args.posonlyargs, *fn.args.args, *fn.args.kwonlyargs)}
           for fn in (old, new)):
        return {}
    domain = json.loads(local["domain"])
    if domain.get(name) != "str?":
        return {}
    strings = {n.value for fn, t in ((old, a), (new, b)) for n in ast.walk(fn)
               if isinstance(n, ast.Constant) and isinstance(n.value, str) and n.lineno <= t.lineno}
    other = "*"
    while other in strings:
        other += "*"
    values = [None, *sorted(strings | {"", other})]
    outcomes = [(v, check(old, a, name, v), check(new, b, name, v)) for v in values]
    results = [(v, x, y) for v, x, y in outcomes if "unknown" not in (x, y)]
    diff = next(((v, x, y) for v, x, y in results if x != y), None)
    status = "unknown"
    if diff:
        status = "different"
    elif len(results) == len(values):
        status = "same" if any(x != "bypass" for _, x, _ in results) else "bypass"
    return dict(path_status=status, path_domain=f"{name}: str | None", path_classes=len(values),
                path_known=len(results), path_example=json.dumps(diff) if diff else "")
