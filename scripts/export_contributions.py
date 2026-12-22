"""Export a contribution appendix from ``git shortlog -sn --no-merges``.

The command writes ``report/tables/contribution_appendix.csv`` by default.
``HEAD`` is passed explicitly because Git's shortlog reads standard input when
it is not attached to a terminal and no revision is supplied.  In an ordinary
interactive terminal this is the same population as the acceptance command
``git shortlog -sn --no-merges``.  Merge commits are excluded.
"""
from __future__ import annotations

import argparse
import csv
import re
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = PROJECT_ROOT / "report" / "tables" / "contribution_appendix.csv"
FIELDS = ["rank", "author", "commits", "share"]
_SHORTLOG_RE = re.compile(r"^\s*(\d+)\s+(.+?)\s*$")


class ShortlogError(RuntimeError):
    """Raised when Git cannot produce a shortlog."""


def shortlog_rows(repo: str | Path = PROJECT_ROOT, *, include_merges: bool = False) -> list[dict]:
    """Return ranked shortlog rows for the current HEAD of *repo*."""
    cmd = [
        "git",
        "-C",
        str(Path(repo).resolve()),
        "-c",
        "i18n.logOutputEncoding=UTF-8",
        "shortlog",
        "-sn",
    ]
    if not include_merges:
        cmd.append("--no-merges")
    cmd.append("HEAD")
    proc = subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        raise ShortlogError(proc.stderr.strip() or "git shortlog failed")

    parsed: list[tuple[int, str]] = []
    for line in proc.stdout.splitlines():
        if not line.strip():
            continue
        match = _SHORTLOG_RE.match(line)
        if not match:
            raise ShortlogError(f"无法解析 shortlog 行：{line!r}")
        parsed.append((int(match.group(1)), match.group(2)))
    total = sum(count for count, _ in parsed)
    if total <= 0:
        raise ShortlogError("shortlog 为空：仓库没有可统计的提交，或 Git 历史不完整")
    return [
        {
            "rank": index,
            "author": author,
            "commits": count,
            "share": f"{count / total:.6f}",
        }
        for index, (count, author) in enumerate(parsed, start=1)
    ]


def write_appendix(rows: list[dict], output: str | Path = DEFAULT_OUTPUT) -> int:
    """Write ranked shortlog rows as UTF-8 CSV and return the row count."""
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row[key] for key in FIELDS})
    return len(rows)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=PROJECT_ROOT, help="读取历史的 Git 仓库目录")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="贡献附录 CSV 输出路径")
    parser.add_argument("--include-merges", action="store_true", help="不传 --no-merges（默认排除合并提交）")
    args = parser.parse_args(argv)

    try:
        rows = shortlog_rows(args.repo, include_merges=args.include_merges)
    except ShortlogError as exc:
        print(f"[contributions] {exc}", file=sys.stderr)
        return 2
    count = write_appendix(rows, args.output)
    total = sum(int(row["commits"]) for row in rows)
    print(f"[contributions] {count} 位作者、{total} 条非合并提交 -> {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
