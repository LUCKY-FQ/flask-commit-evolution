"""将两次改写与 Git 中的原始 AST 核对，只跟踪本文件中的受控切片。"""
import ast
import inspect
import io
import json

import pandas as pd
import pysnooper

from .history import blob_reader, python_changes
from .source_evidence import snapshot


def old_open(mode):
    if mode == "rt":
        mode = "r"
    return mode not in ("r", "rb")


def new_open(mode):
    return mode not in {"r", "rt", "rb"}


def old_cache(cache_timeout):
    return cache_timeout


def new_cache(cache_timeout):
    return cache_timeout is not None


CASES = {
    "6f703a564c97b034eb0e98419595b7fa32d3562a":
        ((old_open, new_open), ["r", "rt", "rb", "w"], "entry", 1060),
    "4b21e2d38ccf66f236c5f1c8a10bd9d7904f2599":
        ((old_cache, new_cache), [None, 0, 60], "at_guard", 536),
}


def validate(fn, original, line, scope):
    body = ast.parse(inspect.getsource(fn)).body[0].body
    i = next(i for i, s in enumerate(original.body) if isinstance(s, ast.If) and s.test.lineno == line)
    prefix = original.body[:i] if scope == "entry" else []
    if (list(map(ast.dump, prefix)) != list(map(ast.dump, body[:-1]))
            or ast.dump(original.body[i].test) != ast.dump(body[-1].value)):
        raise ValueError(f"{fn.__name__} 与历史语句不一致")


def run(repo, conditions):
    trace = io.StringIO()
    rows = []
    diffs = python_changes(repo, list(CASES))
    with blob_reader(repo) as read:
        for sha, (pair, inputs, scope, old_line) in CASES.items():
            record, = conditions.loc[(conditions.commit_hash == sha)
                                     & conditions.old_line.eq(old_line)].itertuples()
            _, x, y = next(f for f in diffs[sha] if f[0] == record.path)
            for fn, oid, line in zip(pair, (x, y), (record.old_line, record.new_line)):
                validate(fn, snapshot(read(oid)).functions[record.function], line, scope)
            before, after = [pysnooper.snoop(output=trace, normalize=True, color=False)(f) for f in pair]
            for value in inputs:
                a, b = bool(before(value)), bool(after(value))
                rows.append(dict(commit_hash=sha, function=record.function, scope=scope,
                                 value=json.dumps(value), before=a, after=b, different=a != b))
    lines = [line for line in trace.getvalue().splitlines() if not line.startswith("Elapsed time:")]
    if not lines:
        raise RuntimeError("未取得 PySnooper 跟踪记录，请检查是否禁用了跟踪")
    return pd.DataFrame(rows), "\n".join(lines) + "\n"
