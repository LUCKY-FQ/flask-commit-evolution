"""只读 Git 对象。提交与第一父版本直接比较，不检出或执行历史代码。"""
from __future__ import annotations

import re
import subprocess
from contextlib import contextmanager
from pathlib import Path


def python_changes(repo: Path, hashes: list[str]) -> dict[str, list[tuple[str, str, str]]]:
    """一次 raw diff 取得各 .py 路径的前后 blob。空端用空字符串表示。"""
    if not hashes or not all(re.fullmatch("[0-9a-f]{40}", h) for h in hashes):
        raise ValueError("需要完整的提交 SHA 列表")
    if not (repo / ".git").exists():
        raise FileNotFoundError(f"请先用 src/collect/clone_repos.py 准备完整仓库：{repo}")
    cmd = ["git", "-C", str(repo), "log", "--stdin", "--no-walk=unsorted", "--root",
           "--diff-merges=first-parent", "--no-renames", "--raw", "--no-abbrev",
           "-z", "--format=%x00%H", "--", "*.py"]
    # 用 NUL 分隔路径，避免空格、换行和中文路径被 Git 转义。
    raw = subprocess.check_output(cmd, input=("\n".join(hashes) + "\n").encode())
    result = {h: [] for h in hashes}
    fields = iter(raw.split(b"\0"))
    for field in fields:
        if not field:
            continue
        if not field.lstrip(b"\n").startswith(b":"):
            sha = field.decode("ascii")
            if sha not in result:
                raise ValueError(f"意外的 Git 提交 {sha}")
            continue
        _, _, old, new, _ = field.split()
        path = next(fields).decode("utf-8")
        pair = [oid.decode() if oid.strip(b"0") else "" for oid in (old, new)]
        result[sha].append((path, *pair))
    return result


@contextmanager
def blob_reader(repo: Path):
    """单个 cat-file 进程按需返回二进制源码，保留 Python 编码声明。"""
    with subprocess.Popen(["git", "-C", str(repo), "cat-file", "--batch"],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        def read(oid: str) -> bytes:
            proc.stdin.write(oid.encode("ascii") + b"\n")
            proc.stdin.flush()
            header = proc.stdout.readline().split()
            if len(header) != 3 or header[:2] != [oid.encode(), b"blob"]:
                raise ValueError(f"无法读取 Git blob {oid}")
            size = int(header[2])
            source = proc.stdout.read(size)
            if len(source) != size or proc.stdout.read(1) != b"\n":
                raise EOFError(f"Git blob 数据不完整 {oid}")
            return source

        try:
            yield read
        finally:
            proc.stdin.close()
