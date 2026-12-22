"""组长模块一键入口：克隆 → 提取 → 清洗 → 生成样本。"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from clean import clean_all
    from clone_repos import clone_or_update
    from common import PROJECT_ROOT, load_yaml, resolve_path
    from extract_commits import extract_all
    from make_sample import make_sample
else:
    from .clean import clean_all
    from .clone_repos import clone_or_update
    from .common import PROJECT_ROOT, load_yaml, resolve_path
    from .extract_commits import extract_all
    from .make_sample import make_sample

DEFAULT_CONFIG = PROJECT_ROOT / "config" / "repos.yaml"
DEFAULT_RAW_DIR = PROJECT_ROOT / "data" / "raw"
DEFAULT_OUT_DIR = PROJECT_ROOT / "data" / "processed"
DEFAULT_SAMPLE_DIR = PROJECT_ROOT / "data" / "sample"
DEFAULT_ALIASES = PROJECT_ROOT / "config" / "authors_aliases.csv"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="运行组长负责的采集与预处理全流程")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG), help="repos.yaml 路径")
    parser.add_argument("--raw-dir", default=str(DEFAULT_RAW_DIR), help="原始仓库目录")
    parser.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR), help="processed 输出目录")
    parser.add_argument("--sample-dir", default=str(DEFAULT_SAMPLE_DIR), help="sample 输出目录")
    parser.add_argument("--aliases", default=str(DEFAULT_ALIASES), help="作者别名表")
    parser.add_argument("--n-commits", type=int, default=300, help="样本提交数")
    parser.add_argument("--skip-clone", action="store_true", help="跳过克隆/更新，直接用已有本地仓库")
    args = parser.parse_args(argv)

    t0 = time.time()
    config_path = resolve_path(args.config)
    raw_dir = resolve_path(args.raw_dir)
    out_dir = resolve_path(args.out_dir)
    sample_dir = resolve_path(args.sample_dir)
    cfg = load_yaml(config_path)

    if not args.skip_clone:
        clone_or_update(cfg.get("repositories") or [], raw_dir)

    extract_dir = raw_dir / "extracted"
    c, f, r = extract_all(cfg, raw_dir, extract_dir)
    print(f"[run] 提取完成：commits={c}, file_changes={f}, releases={r}")

    counts = clean_all(extract_dir, out_dir, resolve_path(args.aliases), cfg)
    print(f"[run] 清洗完成：{counts}")

    sample_counts = make_sample(out_dir, sample_dir, n_commits=args.n_commits)
    print(f"[run] 样本完成：{sample_counts}")
    print(f"[run] 全流程耗时 {time.time() - t0:.1f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
