"""具体语法差异与作用域绑定。仅在 AST 筛出的候选上展开 LibCST。"""
import ast
import io
import tokenize

import libcst as cst
from libcst.metadata import FunctionScope, MetadataWrapper, ScopeProvider


class Comments(cst.CSTVisitor):
    def __init__(self):
        self.values = []

    def visit_Comment(self, node):
        self.values.append(node.value)


def layout(source):
    tree = cst.parse_module(source)
    comments = Comments()
    tree.visit(comments)
    ignored = {tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT}
    tokens = list(tokenize.generate_tokens(io.StringIO(tree.code).readline))
    concrete = [(t.type, t.string) for t in tokens if t.type not in ignored]
    lines = tree.code.split("\n")
    for t in tokens:
        if t.type == tokenize.COMMENT:
            i = t.start[0] - 1
            lines[i] = lines[i][:t.start[1]].rstrip() or None
    return comments.values, concrete, [s for s in lines if s is not None]


def same_ast(before, after):
    try:
        a, x, u = layout(before)
        b, y, v = layout(after)
    except (cst.ParserSyntaxError, tokenize.TokenError, UnicodeError, RecursionError):
        return "cst_failed"
    if a != b:
        return "comments" if u == v else "comments_and_layout"
    return "whitespace" if x == y else "spelling"


class BoundNames(cst.CSTTransformer):
    def __init__(self, names):
        self.names = names
        self.ids = {}

    def leave_Name(self, original_node, updated_node):
        if original_node not in self.names:
            return updated_node
        key = self.names[original_node], original_node.value
        self.ids.setdefault(key, f"__phase4_binding_{len(self.ids)}")
        return updated_node.with_changes(value=self.ids[key])


def normalized(fn):
    wrapper = MetadataWrapper(cst.parse_module(ast.unparse(fn)))
    scopes = wrapper.resolve(ScopeProvider)
    outer = next(s for s in scopes.values() if isinstance(s, FunctionScope)
                 and s.node is wrapper.module.body[0])
    names = {}
    params = {a.name for a in outer.assignments if isinstance(a.node, cst.Param)}
    for assignment in outer.assignments:
        node = assignment.node
        if isinstance(node, cst.Param):
            node = node.name
        if not isinstance(node, cst.Name):
            continue
        kind = "param" if assignment.name in params else "local"
        names[node] = kind
        for reference in assignment.references:
            if any(a.scope is not outer for a in reference.referents):
                return None
            names[reference.node] = kind
    transformer = BoundNames(names)
    return wrapper.module.visit(transformer).code, list(transformer.ids)


def renames(old, new):
    """验证完整规范化函数相同，闭包引用跟随外层绑定，保留属性、自由名和内层遮蔽。"""
    def shape(fn):
        return [type(n) for n in ast.walk(fn)]

    if shape(old) != shape(new):
        return ""
    for fn in (old, new):
        if any(isinstance(n, (ast.Global, ast.Nonlocal, ast.Match, ast.Import, ast.ImportFrom))
               or isinstance(n, ast.Name) and n.id in {"exec", "eval", "locals", "vars"}
               for n in ast.walk(fn)) or "__phase4_binding_" in ast.unparse(fn):
            return ""
    try:
        a, b = normalized(old), normalized(new)
    except (cst.ParserSyntaxError, StopIteration, RecursionError):
        return ""
    if not a or not b or a[0] != b[0] or [k for k, _ in a[1]] != [k for k, _ in b[1]]:
        return ""
    return "|".join(f"{kind} {x} -> {y}" for (kind, x), (_, y) in zip(a[1], b[1]) if x != y)
