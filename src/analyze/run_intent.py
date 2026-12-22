"""从前一轮已核验的 AST 快照生成 M5 对照实验。标签和盲评抽样完全独立。"""
from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from . import classify, enhance, evaluate, intent, metrics_common as common, trends
from .run_evolution import structural_tables

MODELS = (*enhance.MODELS, "intent")


def run(args):
    prior = args.ast_dir
    target = args.output_dir
    if target.resolve() in (prior.resolve(), args.data_dir.resolve()):
        raise ValueError("请选择独立的意图分析输出目录")
    options = argparse.Namespace(**vars(args))
    options.output_dir = prior
    options.reuse_ast = True
    commits, changes, subjects = classify.load_inputs(args.data_dir, args.repo_dir)
    summary = structural_tables(options, commits, changes)
    commits = commits.loc[commits.commit_hash.isin(summary.commit_hash)].copy()
    if len(commits) != len(summary) or not set(commits.commit_hash) <= subjects.keys():
        raise ValueError("提交清单与历史版本不一致")
    changes = changes.loc[changes.commit_hash.isin(commits.commit_hash)]
    classify.assign_baseline(commits, changes, subjects)
    previous = enhance.compare_models(commits, changes, subjects, summary)
    frozen = pd.read_csv(prior / "predictions.csv", keep_default_na=False)
    if not previous.equals(frozen):
        raise ValueError("前四种方法的结果有变化，请先核实实验版本")
    results = intent.predict(commits, changes, subjects, summary, previous, args.repo_dir)
    coverage = evaluate.coverage(results, MODELS)
    for name, table in [("predictions", results), ("coverage", coverage)]:
        common.write_metrics(table, target / f"{name}.csv", list(table))
    commits["commit_type"] = commits.commit_hash.map(results.set_index("commit_hash").intent)
    args.tables_dir = target / "tables"
    trends.write_trends(commits, args)
    print(coverage.to_string(index=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    classify.add_arguments(parser)
    parser.set_defaults(data_dir=common.PROJECT_ROOT / "data/sample",
                        output_dir=common.DEFAULT_DATA_DIR / "intent")
    parser.add_argument("--ast-dir", type=common.resolve_path, default=common.DEFAULT_DATA_DIR / "evolution")
    parser.add_argument("--config", type=common.resolve_path, default=common.DEFAULT_CONFIG)
    run(parser.parse_args())
