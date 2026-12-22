"""同路径、同限定名函数的语句编辑与保守的绑定重命名检测。"""
import ast
import copy
import warnings
from collections import Counter
from difflib import SequenceMatcher
from functools import lru_cache

from .history import blob_reader, python_changes
from .signals import role
from .structure import digest, parse_history

FUNCTION = (ast.FunctionDef, ast.AsyncFunctionDef)
UNSAFE = (*FUNCTION, ast.ClassDef, ast.Lambda, ast.comprehension, ast.Global, ast.Nonlocal,
          ast.Import, ast.ImportFrom, ast.ExceptHandler, ast.Match)


def bindings(fn):
    """按参数位置、局部变量首次写入顺序编号。跳过隐式绑定及嵌套作用域。"""
    args = fn.args
    params = [a.arg for a in (*args.posonlyargs, *args.args, *args.kwonlyargs,
                              args.vararg, args.kwarg) if a]
    local = {}
    for stmt in fn.body:
        for n in ast.walk(stmt):
            if isinstance(n, UNSAFE) or isinstance(n, ast.Name) and n.id in {"locals", "vars", "eval", "exec"}:
                return None
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store) and n.id not in params:
                local.setdefault(n.id, None)
    return params, list(local)


def renames(old, new):
    """只替换参数声明和函数体内的绑定引用，保留默认值、属性、关键字和外部名字。"""
    a, b = bindings(old), bindings(new)
    if not a or not b or list(map(len, a)) != list(map(len, b)):
        return 0, 0
    mapping = {x: y for xs, ys in zip(a, b) for x, y in zip(xs, ys) if x != y}
    if not mapping or set(mapping) & set(mapping.values()):
        return 0, 0
    # 改名前后若有同名自由变量，不能仅凭替换后的文本相同判定为重命名。
    for fn, forbidden in ((old, set(mapping.values())), (new, set(mapping))):
        if any(isinstance(n, ast.Name) and n.id in forbidden for s in fn.body for n in ast.walk(s)):
            return 0, 0
    clone = copy.deepcopy(old)
    for arg in ast.iter_child_nodes(clone.args):
        if isinstance(arg, ast.arg):
            arg.arg = mapping.get(arg.arg, arg.arg)
    for s in clone.body:
        for n in ast.walk(s):
            if isinstance(n, ast.Name):
                n.id = mapping.get(n.id, n.id)
    if ast.dump(clone) != ast.dump(new):
        return 0, 0
    return tuple(sum(name in mapping for name in names) for names in a)


def statements(before, after):
    """匹配完整的函数体直接子语句，先抵消移位，再在各替换区间内配对更新。"""
    a, b = ([digest(ast.dump(s)) for s in side] for side in (before, after))
    chunks = [(a[i:j], b[k:l]) for op, i, j, k, l in SequenceMatcher(
        None, a, b, autojunk=False).get_opcodes() if op != "equal"]
    removed, added = (Counter(x for pair in chunks for x in pair[i]) for i in (0, 1))
    moved = removed & added
    left, right = moved.copy(), moved.copy()

    def remaining(seq, counts):
        n = 0
        for x in seq:
            if counts[x]:
                counts[x] -= 1
            else:
                n += 1
        return n

    updates = sum(min(remaining(xs, left), remaining(ys, right)) for xs, ys in chunks)
    return Counter(insert=added.total() - moved.total() - updates,
                   delete=removed.total() - moved.total() - updates,
                   update=updates, reorder=moved.total())


def snapshot(source):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", (SyntaxWarning, DeprecationWarning))
        tree, _ = parse_history(source)
    functions, rest = {}, []

    def collect(scope, prefix):
        if ast.get_docstring(scope, clean=False) is not None:
            scope.body.pop(0)
        for n in scope.body:
            if isinstance(n, ast.ClassDef):
                collect(n, prefix + n.name + ".")
                n.body = []
            elif isinstance(n, FUNCTION):
                if ast.get_docstring(n, clean=False) is not None:
                    n.body.pop(0)
                key = prefix + n.name
                functions[key] = n if key not in functions else None
                continue
            rest.append((prefix, digest(ast.dump(n))))

    collect(tree, "")
    for fn in functions.values():
        if fn:
            fn.fingerprint = digest(ast.dump(fn))
    return functions, rest


def test_calls(funcs):
    """仅保留有断言或异常期望的测试函数内的调用，按方法末段弱关联。"""
    for key, fn in funcs.items():
        if not fn or not fn.name.startswith("test"):
            continue
        nodes = list(ast.walk(fn))
        calls = [n.func for n in nodes if isinstance(n, ast.Call)]
        names = [n.id if isinstance(n, ast.Name) else n.attr for n in calls
                 if isinstance(n, (ast.Name, ast.Attribute))]
        if any(isinstance(n, ast.Assert) for n in nodes) or any(
                name.startswith("assert") or name == "raises" for name in names):
            yield from ((key, name) for name in names)


FIELDS = ("insert", "delete", "update", "reorder", "param_rename", "local_rename",
          "renamed_functions", "changed_functions", "default_change", "return_change",
          "linked_tests", "rename_only", "incomplete")


def compare(pairs):
    counts = Counter()
    targets, calls = set(), set()
    mixed = False
    for kind, (a, rest_a), (b, rest_b) in pairs:
        if kind == "test":
            calls.update(name for _, name in Counter(test_calls(b)) - Counter(test_calls(a)))
            continue
        mixed |= rest_a != rest_b or a.keys() != b.keys()
        for k in a.keys() & b.keys():
            old, new = a[k], b[k]
            if not old or not new:
                mixed = True
                continue
            if old.fingerprint == new.fingerprint:
                continue
            counts["changed_functions"] += 1
            targets.add(old.name)
            counts.update(statements(old.body, new.body))
            params, local = renames(old, new)
            counts.update(param_rename=params, local_rename=local, renamed_functions=int(bool(params or local)))

            def defaults(fn):
                return [ast.dump(v) if v else None for v in (*fn.args.defaults, *fn.args.kw_defaults)]

            def returns(fn):
                return Counter(ast.dump(n) for n in ast.walk(fn) if isinstance(n, ast.Return))

            counts["default_change"] += (len(defaults(old)) == len(defaults(new))
                                         and defaults(old) != defaults(new))
            counts["return_change"] += not (params or local) and returns(old) != returns(new)
    counts["linked_tests"] = len(targets & calls)
    counts["rename_only"] = int(not mixed and 0 < counts["renamed_functions"] == counts["changed_functions"])
    return {k: counts[k] for k in FIELDS}


def extract(repo, commits, changes):
    paths = {(f.commit_hash, f.file_path): role(f) for f in changes.itertuples(index=False)
             if f.file_path.endswith(".py")}
    relevant = {sha for (sha, _), kind in paths.items() if kind in {"product", "test"}}
    hashes = [h for h in commits.loc[~commits.is_merge, "commit_hash"] if h in relevant]
    diffs = python_changes(repo, hashes) if hashes else {}
    with blob_reader(repo) as read:
        @lru_cache(maxsize=64)
        def load(oid):
            return snapshot(read(oid)) if oid else ({}, [])

        for sha, files in diffs.items():
            pairs = []
            try:
                for path, a, b in files:
                    kind = paths.get((sha, path))
                    if kind in {"product", "test"}:
                        pairs.append((kind, load(a), load(b)))
                yield sha, compare(pairs)
            except (SyntaxError, ValueError, RecursionError):
                yield sha, {k: int(k == "incomplete") for k in FIELDS}
