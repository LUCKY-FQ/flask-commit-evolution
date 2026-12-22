"""C 模块一键入口：生成贡献者结构、bus factor 与发布节奏全部指标。"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import contributors
    import releases
    from metrics_common import add_common_args, resolve_run_options
else:
    from . import contributors, releases
    from .metrics_common import add_common_args, resolve_run_options


def run_all(options: dict, log=print) -> dict[str, int]:
    counts = {}
    counts.update(contributors.run(log=log, **options))
    counts.update(releases.run(log=log, **options))
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="一键生成贡献者结构与发布节奏指标 CSV")
    add_common_args(parser)
    args = parser.parse_args(argv)
    options = resolve_run_options(args)
    counts = run_all(options, log=print)
    print(f"[metrics-c] 全部指标已写出：{counts} -> {options['out_dir']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
