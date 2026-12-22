"""生成 M1–M6、逐组删减预测与可追溯的语句级证据。此步骤不读任何评价标签。"""
import argparse
from pathlib import Path

import pandas as pd

from . import classify, edits, enhance, evaluate, intent, metrics_common as common, signals
from .run_evolution import structural_tables
from .run_intent import MODELS as PRIOR


def inputs(args):
    commits, changes, subjects = classify.load_inputs(args.data_dir, args.repo_dir)
    opts = argparse.Namespace(**vars(args))
    opts.output_dir, opts.reuse_ast = args.ast_dir, True
    summary = structural_tables(opts, commits, changes)
    commits = commits.loc[commits.commit_hash.isin(summary.commit_hash)].copy()
    if len(commits) != len(summary) or not set(commits.commit_hash) <= subjects.keys():
        raise ValueError("输入清单与历史快照不符")
    changes = changes.loc[changes.commit_hash.isin(commits.commit_hash)]
    classify.assign_baseline(commits, changes, subjects)
    base = enhance.compare_models(commits, changes, subjects, summary)
    info = dict(signals.evidence(args.repo_dir, commits, changes))
    fine = dict(edits.extract(args.repo_dir, commits, changes))
    rows = base.merge(summary, on="commit_hash", validate="one_to_one")
    previous = []
    for r in rows.itertuples(index=False):
        h = r.commit_hash
        previous.append(("other", "merge") if r.is_merge else
                        intent.decide(subjects[h], r.ast, info[h], r))
    base[["intent", "intent_rule"]] = previous
    if not base.equals(pd.read_csv(args.intent_dir / "predictions.csv", keep_default_na=False)):
        raise ValueError("M1–M5 与历史预测不一致，请核实输入及版本")
    return base, rows, subjects, info, fine


def run(args):
    from .reliability import GROUPS, decide
    if args.output_dir.resolve() in {p.resolve() for p in (args.data_dir, args.ast_dir, args.intent_dir)}:
        raise ValueError("请使用独立的输出目录")
    base, rows, subjects, info, fine = inputs(args)
    variants = ["without_" + group for group in GROUPS]
    decisions, evidence = [], []
    for r in rows.itertuples(index=False):
        h = r.commit_hash
        if r.is_merge:
            decisions.append(["other", "merge", "", 0, False, *(["other"] * len(GROUPS))])
            continue
        features = fine.get(h, dict.fromkeys(edits.FIELDS, 0))
        evidence.append(dict(commit_hash=h, **features))
        data = subjects[h], info[h], features, r
        decisions.append([*decide(*data), *(decide(*data, omit=g)[0] for g in GROUPS)])
    base[["reliable", "rule", "second", "margin", "abstain", *variants]] = pd.DataFrame(decisions)
    coverage = evaluate.coverage(base, (*PRIOR, "reliable", *variants))
    for name, frame in (("predictions", base), ("edits", pd.DataFrame(evidence)), ("coverage", coverage)):
        common.write_metrics(frame, args.output_dir / f"{name}.csv", list(frame))
    print(coverage.to_string(index=False))


def options():
    parser = argparse.ArgumentParser(description=__doc__)
    classify.add_arguments(parser)
    root = common.DEFAULT_DATA_DIR
    parser.set_defaults(data_dir=root / "check-full", output_dir=root / "reliability")
    parser.add_argument("--config", type=Path, default=common.DEFAULT_CONFIG)
    parser.add_argument("--ast-dir", type=Path, default=root / "evolution-full")
    parser.add_argument("--intent-dir", type=Path, default=root / "intent-study/full")
    return parser.parse_args()


if __name__ == "__main__":
    run(options())
