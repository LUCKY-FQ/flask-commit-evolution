"""B 扩展实验。默认读取小组样本，所有结果写入独立目录。"""
from __future__ import annotations

import argparse
import json
import sys
from hashlib import sha256
from pathlib import Path

import pandas as pd

from . import ast_changes, classify, enhance, evaluate, metrics_common as common, trends

AST_FILES = ("structure.py", "history.py", "matching.py", "ast_changes.py")


def checksum(path):
    return sha256(path.read_bytes()).hexdigest()


def structural_tables(args, commits, changes):
    """只复用同一解释器、源码和输入生成的明细。缓存是普通 CSV。"""
    root = args.output_dir
    manifest = root / "ast_manifest.json"
    inputs = {"python": sys.version.split()[0], "config": checksum(args.config)}
    for name in AST_FILES:
        inputs[name] = checksum(Path(__file__).with_name(name))
    for name in ("commits.csv", "file_changes.csv"):
        inputs[name] = checksum(args.data_dir / name)
    files = ("structure.csv", "events.csv", "diagnostics.csv")
    if args.reuse_ast:
        prior = json.loads(manifest.read_text(encoding="utf-8"))
        if prior["inputs"] != inputs or any(checksum(root / k) != prior["outputs"][k] for k in files):
            raise ValueError("输入、解析环境或缓存已改变，请去掉 --reuse-ast 重新生成")
        print("[AST] 已校验缓存，复用结构分析结果")
        return pd.read_csv(root / files[0])

    summary, events, issues, stats = ast_changes.analyze(commits, changes, args.repo_dir)
    for name, table in zip(files, (summary, events, issues)):
        common.write_metrics(table, root / name, list(table))
    data = {"inputs": inputs, "outputs": {k: checksum(root / k) for k in files}, "stats": stats}
    manifest.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    print("[AST]", stats)
    return summary


def run(args):
    root = args.output_dir
    commits, changes, subjects = classify.load_inputs(args.data_dir, args.repo_dir)
    if set(commits.repo) != {"flask"} or not set(commits.commit_hash) <= subjects.keys():
        raise ValueError("实验要求完整的 Flask 本地历史；请检查 --repo-dir 与提交 SHA")
    start, end = common.load_window_config(args.config)
    if start:
        commits = commits.loc[commits["_date"] >= pd.Timestamp(start)]
    if end:
        commits = commits.loc[commits["_date"] <= pd.Timestamp(end)]
    if commits.empty:
        raise ValueError("分析窗口没有提交")
    changes = changes.loc[changes.commit_hash.isin(commits.commit_hash)]
    commits = classify.assign_baseline(commits.copy(), changes, subjects)
    summary = structural_tables(args, commits, changes)
    predictions = enhance.compare_models(commits, changes, subjects, summary)
    coverage = evaluate.coverage(predictions)
    for name, table in [("predictions", predictions), ("coverage", coverage)]:
        common.write_metrics(table, root / f"{name}.csv", list(table))
    commits["commit_type"] = commits.commit_hash.map(predictions.set_index("commit_hash").ast)
    args.tables_dir = root / "tables"
    trends.write_trends(commits, args)
    for name, hashes in evaluate.samples(predictions, subjects):
        template = pd.DataFrame({
            "commit_hash": hashes, "review_type": "", "notes": "",
            "url": [f"https://github.com/pallets/flask/commit/{h}" for h in hashes],
        })
        path = root / f"{name}.csv"
        if path.exists():
            prior = pd.read_csv(path, keep_default_na=False)
            if prior.commit_hash.tolist() != hashes:
                raise ValueError(f"抽样变化，请为新实验另设 --output-dir，保留原标注 {path}")
        else:
            common.write_metrics(template, path, list(template))
    print(coverage.to_string(index=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    classify.add_arguments(parser)
    parser.set_defaults(data_dir=common.PROJECT_ROOT / "data/sample",
                        output_dir=common.DEFAULT_DATA_DIR / "evolution")
    parser.add_argument("--config", type=common.resolve_path, default=common.DEFAULT_CONFIG)
    parser.add_argument("--reuse-ast", action="store_true", help="仅用核验通过的同一批 AST 结果重跑分类")
    run(parser.parse_args())
