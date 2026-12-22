"""从 processed 数据生成固定随机种子的样本，供全组开发与测试使用。"""
from __future__ import annotations

import argparse
import random
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from common import (
        AUTHOR_FIELDS,
        COMMIT_FIELDS,
        FILE_CHANGE_FIELDS,
        PROJECT_ROOT,
        RELEASE_FIELDS,
        read_csv,
        resolve_path,
        write_csv,
    )
else:
    from .common import (
        AUTHOR_FIELDS,
        COMMIT_FIELDS,
        FILE_CHANGE_FIELDS,
        PROJECT_ROOT,
        RELEASE_FIELDS,
        read_csv,
        resolve_path,
        write_csv,
    )

DEFAULT_PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"
DEFAULT_SAMPLE_DIR = PROJECT_ROOT / "data" / "sample"
DEFAULT_SAMPLE_COMMITS = 300


def make_sample(processed_dir: Path, sample_dir: Path, n_commits: int = 300, seed: int = 42) -> dict[str, int]:
    commits = read_csv(processed_dir / "commits.csv")
    file_changes = read_csv(processed_dir / "file_changes.csv")
    authors = read_csv(processed_dir / "authors.csv")
    releases = read_csv(processed_dir / "releases.csv")

    if n_commits > 0 and len(commits) > n_commits:
        rng = random.Random(seed)
        picked = sorted(rng.sample(range(len(commits)), n_commits), key=lambda i: (commits[i]["author_date"], commits[i]["commit_hash"]))
        sample_commits = [commits[i] for i in picked]
    else:
        sample_commits = commits

    commit_hashes = {row["commit_hash"] for row in sample_commits}
    sample_changes = [row for row in file_changes if row["commit_hash"] in commit_hashes]
    author_ids = {row["author_id"] for row in sample_commits}
    sample_authors = [row for row in authors if row["author_id"] in author_ids]
    sample_releases = releases  # 版本 tag 数量通常较少，全量保留

    sample_dir.mkdir(parents=True, exist_ok=True)
    counts = {
        "commits": write_csv(sample_dir / "commits.csv", COMMIT_FIELDS, sample_commits),
        "file_changes": write_csv(sample_dir / "file_changes.csv", FILE_CHANGE_FIELDS, sample_changes),
        "releases": write_csv(sample_dir / "releases.csv", RELEASE_FIELDS, sample_releases),
        "authors": write_csv(sample_dir / "authors.csv", AUTHOR_FIELDS, sample_authors),
    }
    readme = (
        "# data/sample 说明\n\n"
        f"- 生成命令：`python src/collect/make_sample.py --n-commits {n_commits} --seed {seed}`\n"
        f"- commits：在全部 {len(commits)} 条提交中按固定随机种子抽取 {len(sample_commits)} 条，并按时间升序输出。\n"
        "- file_changes：仅保留样本提交对应的行。\n"
        "- authors：仅保留样本提交涉及的作者。\n"
        f"- releases：全量保留（共 {len(sample_releases)} 条；tag 总数天然少于 200，故不抽样）。\n"
        "- 字段口径与 `docs/data_dictionary.md` 一致；`commit_type` 在样本中暂为空，由 B 的脚本回填。\n"
    )
    (sample_dir / "README.md").write_text(readme, encoding="utf-8")
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="生成 data/sample 联调样本")
    parser.add_argument("--processed-dir", default=str(DEFAULT_PROCESSED_DIR), help="processed 目录")
    parser.add_argument("--sample-dir", default=str(DEFAULT_SAMPLE_DIR), help="sample 输出目录")
    parser.add_argument("--n-commits", type=int, default=DEFAULT_SAMPLE_COMMITS, help="抽样提交数")
    parser.add_argument("--seed", type=int, default=42, help="随机种子")
    args = parser.parse_args(argv)

    counts = make_sample(resolve_path(args.processed_dir), resolve_path(args.sample_dir), args.n_commits, args.seed)
    print(f"[sample] 已写出：{counts}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
