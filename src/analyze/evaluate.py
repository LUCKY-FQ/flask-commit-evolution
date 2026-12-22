"""固定抽样、盲标校验与配对比较。没有完整标签时只报告覆盖率。"""
from __future__ import annotations

import argparse
import random
from pathlib import Path

import pandas as pd

from .classify import TYPES
from .enhance import MODELS
from .metrics_common import PROJECT_ROOT, write_metrics


def coverage(predictions, models=MODELS):
    regular = predictions.loc[~predictions.is_merge]
    rows = []
    for model in models:
        known = regular[model].ne("other")
        rows.append((model, len(regular), known.sum(), (~known).sum(), known.mean(),
                     regular[model].ne(regular.baseline).sum()))
    return pd.DataFrame(rows, columns=["model", "total", "classified", "other", "coverage", "vs_baseline"])


def samples(predictions, subjects, sample_dir=PROJECT_ROOT / "data/sample"):
    """复用首版 50 条开发样本，另从样本外抽取评价集，不按预测标签筛选。"""
    regular = set(predictions.loc[~predictions.is_merge, "commit_hash"])
    sample = pd.read_csv(sample_dir / "commits.csv")
    dev = sample.loc[~sample.is_merge, "commit_hash"].tolist()
    selected = random.Random(42).sample(dev, 50)
    if set(selected) <= regular:
        yield "review50", selected
    seen = {subjects[h].casefold() for h in dev if h in subjects}
    pool = [h for h in sorted(regular - set(dev)) if subjects[h].casefold() not in seen]
    if len(pool) >= 150:
        yield "holdout150", random.Random(2026).sample(pool, 150)


def score(predictions, labels, expected, models=MODELS):
    """按 SHA 对齐，不允许丢行、重复、未标注、额外样本或机器预测列代替标签。"""
    labels = labels.set_index("commit_hash")["review_type"].str.strip()
    if not labels.index.is_unique or set(labels.index) != set(expected):
        raise ValueError("请使用对应批次的全部 SHA，每条恰好一次")
    if not labels.isin(TYPES).all():
        raise ValueError("请用八类之一标完所有记录，无法归类用 other")
    p = predictions.set_index("commit_hash").loc[expected]
    if p.is_merge.any() or not p.index.is_unique:
        raise ValueError("评价集不能包含合并或重复提交")
    truth = labels.loc[expected]
    baseline = p.baseline.eq(truth)
    overall, classes, matrices = [], [], []
    for model in models:
        matrix = pd.crosstab(truth, p[model]).reindex(index=TYPES, columns=TYPES, fill_value=0)
        matrix.index.name = "actual"
        matrices.append(matrix.reset_index().assign(model=model))
        scores = []
        for k in TYPES:
            tp, actual, predicted = matrix.at[k, k], matrix.loc[k].sum(), matrix[k].sum()
            precision = tp / predicted if predicted else 0
            recall = tp / actual if actual else 0
            f1 = 2 * tp / (actual + predicted) if actual + predicted else 0
            classes.append((model, k, actual, predicted, precision, recall, f1))
            scores.append(f1)
        correct = p[model].eq(truth)
        overall.append((model, len(p), correct.mean(), sum(scores) / len(TYPES),
                        (correct & ~baseline).sum(), (~correct & baseline).sum()))
    return {
        "scores": pd.DataFrame(overall, columns=["model", "n", "accuracy", "macro_f1", "wins", "losses"]),
        "per_class": pd.DataFrame(classes, columns=["model", "label", "n", "predicted", "precision", "recall", "f1"]),
        "confusion": pd.concat(matrices, ignore_index=True),
        "comparison": p.assign(actual=truth).reset_index(),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_dir", type=Path, help="run_evolution 输出目录")
    parser.add_argument("batch", choices=["review50", "holdout150"])
    parser.add_argument("labels", type=Path, help="人工填写后另存的 CSV")
    args = parser.parse_args()
    root = args.run_dir
    expected = pd.read_csv(root / f"{args.batch}.csv").commit_hash.tolist()
    labels = pd.read_csv(args.labels, dtype=str, keep_default_na=False)
    results = score(pd.read_csv(root / "predictions.csv"), labels, expected)
    for name, table in results.items():
        write_metrics(table, root / args.batch / f"{name}.csv", list(table))
    print(results["scores"].to_string(index=False))


if __name__ == "__main__":
    main()
