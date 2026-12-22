"""仅比较条件的真值。属性读视作稳定、无副作用的输入，不导入历史代码。"""
import ast
import json
import operator

import z3


class Unsupported(ValueError):
    pass


OPS = {ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt, ast.LtE: operator.le,
       ast.Gt: operator.gt, ast.GtE: operator.ge, ast.Is: operator.eq, ast.IsNot: operator.ne}


def symbol(node):
    root = node
    while isinstance(root, ast.Attribute):
        root = root.value
    if not isinstance(root, ast.Name):
        raise Unsupported(type(root).__name__)
    return ast.unparse(node)


def literal(node):
    if isinstance(node, ast.Constant) and type(node.value) in (type(None), bool, int, str):
        return node.value
    if (isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub)
            and isinstance(node.operand, ast.Constant) and type(node.operand.value) is int):
        return -node.operand.value
    raise Unsupported("non_literal")


class Domain:
    """可空字符串以常量、空串、其余非空串划分。仅做真值测试的对象用三种状态。"""

    def __init__(self):
        self.types = {}
        self.strings = [None, ""]
        self.inputs = set()
        self.members = {}

    def typed(self, key, kind):
        if self.types.get(key) not in (None, "truth?", kind) or key in self.members.values():
            raise Unsupported("mixed_types")
        self.types[key] = kind
        self.inputs.add(key)

    def require(self, key, value, op):
        if isinstance(op, (ast.Is, ast.IsNot)) and value is not None and type(value) is not bool:
            raise Unsupported("identity")
        if type(value) is not int and type(op) not in (ast.Eq, ast.NotEq, ast.Is, ast.IsNot):
            raise Unsupported("ordering")
        kind = {bool: "bool?", int: "int", str: "str?", type(None): "truth?"}[type(value)]
        prev = self.types.get(key)
        if prev and prev != kind:
            if "int" in (prev, kind) or "truth?" not in (prev, kind):
                raise Unsupported("mixed_types")
            kind = prev if kind == "truth?" else kind
        self.types[key] = kind
        if isinstance(value, str) and value not in self.strings:
            self.strings.append(value)

    def values(self, key):
        if self.types[key] == "int":
            return None
        if self.types[key] == "str?":
            other = "*"
            while other in self.strings:
                other += "*"
            return [*self.strings, other]
        if self.types[key] == "builtin":
            # 用类型和空/非空两种真值表示普通内置实例。剩余实例归入 other。
            return [None, *({"type": name, "truth": truth} for name in BUILTINS
                            for truth in (False, True))]
        if self.types[key] == "sentinel":
            return [None, 0, 1, {"singleton": True}]
        return [None, False, True] if self.types[key] == "bool?" else [None, 0, 1]

    def atom(self, left, op, right, collect):
        if isinstance(op, (ast.In, ast.NotIn)):
            if isinstance(right, (ast.Name, ast.Attribute)) and isinstance(left, ast.Name):
                # 对同一个映射仅允许一个键，记录该键是否存在。None 也可作字典键。
                key, mapping = symbol(left), symbol(right)
                if collect:
                    if self.types.get(key) == "builtin":
                        raise Unsupported("unhashable_key")
                    if self.members.setdefault(mapping, key) != key:
                        raise Unsupported("multiple_keys")
                    self.inputs.update((key, mapping))
                    self.types.setdefault(key, None)
                exists = z3.Bool("contains:" + mapping)
                return z3.Not(exists) if isinstance(op, ast.NotIn) else exists
            if not isinstance(right, (ast.Tuple, ast.List, ast.Set)) or not right.elts:
                raise Unsupported("membership")
            expr = z3.Or([self.atom(left, ast.Eq(), v, collect) for v in right.elts])
            return z3.Not(expr) if isinstance(op, ast.NotIn) else expr
        if (isinstance(op, (ast.Is, ast.IsNot)) and isinstance(right, ast.Name)
                and right.id in {"_sentinel", "_missing"}):
            key = symbol(left)
            if collect:
                self.typed(key, "sentinel")
                if getattr(self, "sentinel", right.id) != right.id or key == right.id:
                    raise Unsupported("sentinel_alias")
                self.sentinel = right.id
            return OPS[type(op)](z3.Int(key), 3)
        reverse = isinstance(right, (ast.Name, ast.Attribute))
        if reverse:
            left, right = right, left
        key, value = symbol(left), literal(right)
        if collect:
            self.inputs.add(key)
            self.require(key, value, op)
            return z3.BoolVal(True)
        values = self.values(key)
        x, y = z3.Int(key), values.index(value) if values else value
        return OPS[type(op)](y, x) if reverse else OPS[type(op)](x, y)

    def predicate(self, node, collect=False):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id == "isinstance" and len(node.args) == 2 and not node.keywords):
            key, types = symbol(node.args[0]), node.args[1]
            items = types.elts if isinstance(types, ast.Tuple) else [types]
            if not all(isinstance(t, ast.Name) and t.id in BUILTINS[:-1] for t in items):
                raise Unsupported("dynamic_type")
            allowed = {t.id for t in items}
            if "int" in allowed:
                allowed.add("bool")
            if collect:
                self.typed(key, "builtin")
            return z3.Or([z3.Int(key) == i for i, v in enumerate(self.values(key))
                          if v and v["type"] in allowed])
        if isinstance(node, ast.BoolOp):
            group = z3.And if isinstance(node.op, ast.And) else z3.Or
            return group([self.predicate(n, collect) for n in node.values])
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            return z3.Not(self.predicate(node.operand, collect))
        if isinstance(node, ast.Compare):
            return z3.And([self.atom(a, op, b, collect) for a, op, b in zip(
                [node.left, *node.comparators], node.ops, node.comparators)])
        if isinstance(node, ast.Constant):
            return z3.BoolVal(bool(literal(node)))
        key = symbol(node)
        if collect:
            self.inputs.add(key)
            self.types.setdefault(key, None)
            return z3.BoolVal(True)
        if self.types[key] == "builtin":
            return z3.And(z3.Int(key) > 0, z3.Int(key) % 2 == 0)
        return z3.Int(key) != 0 if self.types[key] == "int" else z3.Int(key) >= 2


BUILTINS = ("bool", "int", "str", "bytes", "bytearray", "dict", "list", "tuple", "other")


def verify(before, after):
    domain = Domain()
    try:
        domain.predicate(before, collect=True)
        original = domain.inputs
        domain.inputs = set()
        domain.predicate(after, collect=True)
        if not (original <= domain.inputs or domain.inputs <= original):
            raise Unsupported("different_inputs")
        names = sorted(domain.types)
        reads = names + list(domain.members)
        if set(names) & domain.members.keys() or getattr(domain, "sentinel", None) in reads:
            raise Unsupported("mixed_inputs")
        if any(b.startswith(a + ".") for a in reads for b in reads):
            raise Unsupported("dependent_reads")
        for key in names:
            domain.types[key] = domain.types[key] or "truth?"
        left, right = domain.predicate(before), domain.predicate(after)
    except Unsupported as exc:
        return dict(status="unsupported", reason=str(exc))
    solver = z3.Solver()
    solver.set(timeout=250)
    for key in names:
        if values := domain.values(key):
            solver.add(z3.Int(key) >= 0, z3.Int(key) < len(values))
    solver.add(z3.Xor(left, right))
    result = solver.check()
    types = {**domain.types, **{m: f"mapping[{k}]" for m, k in domain.members.items()}}
    if hasattr(domain, "sentinel"):
        types[domain.sentinel] = "unique_truthy_object"
    info = dict(domain=json.dumps(types, sort_keys=True))
    if result == z3.unsat:
        return dict(status="equivalent", **info)
    if result == z3.unknown:
        reason = solver.reason_unknown()
        return dict(status="timeout" if "timeout" in reason else "unknown", reason=reason, **info)
    model = solver.model()
    witness = {}
    for key in names:
        index = model.eval(z3.Int(key), model_completion=True).as_long()
        values = domain.values(key)
        witness[key] = values[index] if values else index
    for mapping, key in domain.members.items():
        found = z3.is_true(model.eval(z3.Bool("contains:" + mapping), model_completion=True))
        witness[mapping] = {"keys": [witness[key]] if found else []}
    return dict(status="changed", witness=json.dumps(witness),
                before_truth=z3.is_true(model.eval(left)), after_truth=z3.is_true(model.eval(right)), **info)
