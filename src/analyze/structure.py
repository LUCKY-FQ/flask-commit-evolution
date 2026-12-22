"""提取模块公开层次的定义信息，不导入历史模块或保留整棵语法树。"""
from __future__ import annotations

import ast
import io
import re
import tokenize
import warnings
from dataclasses import dataclass
from hashlib import blake2b


@dataclass(frozen=True, slots=True)
class Definition:
    owner: str
    name: str
    line: int
    signature: bytes
    body: bytes
    doc: bytes
    fragments: frozenset[int]

    @property
    def qualname(self):
        return f"{self.owner}.{self.name}" if self.owner else self.name

    @property
    def exact(self):
        return self.name, self.signature, self.body, self.doc


@dataclass(frozen=True, slots=True)
class Snapshot:
    functions: tuple[Definition, ...] = ()
    bases: tuple[tuple[str, str], ...] = ()
    structure: bytes = b""
    error: str = ""
    legacy_lines: tuple[int, ...] = ()


def digest(text: str) -> bytes:
    return blake2b(text.encode("utf-8", errors="surrogatepass"), digest_size=16).digest()


def fragments(body: list[ast.stmt]) -> frozenset[int]:
    """用 AST 节点序列的连续四元组估算相似度。仅本次进程内比较。"""
    tokens = []
    for stmt in body:
        for node in ast.walk(stmt):
            # 保留被调用名称、成员和常量，降低只有控制流相同的误配。
            value = (node.id if isinstance(node, ast.Name) else
                     node.attr if isinstance(node, ast.Attribute) else
                     repr(node.value) if isinstance(node, ast.Constant) else "")
            tokens.append((type(node), value))
    return frozenset(hash(tuple(tokens[i:i + 4])) for i in range(len(tokens) - 3))


def parse_history(source: bytes):
    """仅修复解析器指向的单行旧语法。保留位置，无法确认的形式继续报错。"""
    repaired = []
    lines = None
    while True:
        try:
            return ast.parse(source if lines is None else "".join(lines)), tuple(repaired)
        except SyntaxError as exc:
            if not exc.lineno or not exc.text or exc.lineno in repaired or len(repaired) >= 32:
                raise
            if lines is None:
                encoding, _ = tokenize.detect_encoding(io.BytesIO(source).readline)
                lines = source.decode(encoding).splitlines(keepends=True)
            i = exc.lineno - 1
            line = lines[i].strip()
            if match := re.fullmatch(r"except ([\w.]+),\s*([a-z_]\w*):", line):
                replacement = f"except {match[1]} as {match[2]}:"
            elif re.fullmatch(r"raise [\w.\[\]]+(?:,\s*[\w.\[\]]+){1,2}", line):
                # 保留旧式 raise 的各操作数，不假定它和现代异常构造等价。
                replacement = f"raise __legacy_raise__({line[6:]})"
            elif line.startswith("print ") and not line.startswith("print >>") and not line.endswith("\\"):
                replacement = f"__legacy_print__({line[6:]})"
            else:
                raise
            lines[i] = lines[i].replace(line, replacement, 1)
            repaired.append(exc.lineno)


def parse_source(source: bytes) -> Snapshot:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", SyntaxWarning)
            warnings.simplefilter("ignore", DeprecationWarning)
            tree, legacy = parse_history(source)
    except (SyntaxError, ValueError, UnicodeError, RecursionError) as exc:
        return Snapshot(error=f"{type(exc).__name__}: {exc}")

    functions, bases = [], []

    def collect(scope, owner=""):
        # 仅剥离模块、类和直接方法的文档字符串，保留嵌套函数作为外层实现的一部分。
        if ast.get_docstring(scope, clean=False) is not None:
            scope.body.pop(0)
        for node in scope.body:
            if isinstance(node, ast.ClassDef):
                name = f"{owner}.{node.name}" if owner else node.name
                bases.append((name, ", ".join(ast.unparse(b) for b in node.bases)))
                collect(node, name)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                doc = ast.get_docstring(node, clean=False)
                if doc is not None:
                    node.body.pop(0)
                header = [node.args, *node.decorator_list, *getattr(node, "type_params", [])]
                if node.returns is not None:
                    header.append(node.returns)
                signature = (type(node).__name__, len(node.decorator_list), node.returns is not None,
                             tuple(ast.dump(n) for n in header))
                functions.append(Definition(
                    owner, node.name, node.lineno, digest(repr(signature)),
                    digest(ast.dump(ast.Module(body=node.body, type_ignores=[]))),
                    digest(repr(doc)), fragments(node.body),
                ))

    collect(tree)
    return Snapshot(tuple(functions), tuple(bases), digest(ast.dump(tree)), legacy_lines=legacy)
