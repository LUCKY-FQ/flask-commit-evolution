"""重建留出样本，核对 AI 盲标清单，比较五种分类方法。"""
import argparse
import json
import random
import re
import subprocess
from math import comb
from pathlib import Path

import pandas as pd

from src.analyze import classify, evaluate
from src.analyze.metrics_common import write_metrics
from src.analyze.run_intent import MODELS

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data/processed"
REPO = ROOT / "data/raw/flask"
REV = "49943b5a94413a530761350f04e896f76e8d620e"


def draw(commits, prior, tables, *, extra=(), seed=314159):
    """抽样只用历史记录、旧清单和补丁，不依赖任何版本的预测。"""
    regular = commits.loc[~commits.is_merge, "commit_hash"]
    excluded = set(regular.iloc[:32])
    excluded.update(extra)
    for path in (ROOT / "data/sample/commits.csv", prior / "review50.csv",
                 prior / "holdout150.csv", tables / "table_ast_cases.csv"):
        excluded.update(pd.read_csv(path, usecols=["commit_hash"]).commit_hash)
    subjects = classify.read_subjects(REPO)

    def title(h):
        return " ".join(re.sub(r"\s*\(#\d+\)\s*$", "", subjects[h]).casefold().split())

    cmd = ["git", "-C", str(REPO), "log", "--no-merges", "--format=%H", "-p",
           "--no-renames", "--no-ext-diff", "--no-textconv", REV]
    with subprocess.Popen(cmd, stdout=subprocess.PIPE) as proc:
        ids = subprocess.check_output(["git", "patch-id", "--stable"], stdin=proc.stdout)
        if proc.wait():
            raise RuntimeError("请核实本地 Flask 历史与指定版本")
    patches = {h: key for key, h in (line.split() for line in ids.decode().splitlines())}
    seen_titles = {title(h) for h in excluded}
    seen_patches = {patches.get(h) for h in excluded} | {None}
    pool = sorted(h for h in set(regular) - excluded if title(h) and title(h) not in seen_titles
                  and patches.get(h) not in seen_patches)
    rng = random.Random(seed)
    rng.shuffle(pool)
    chosen = []
    for h in pool:
        if title(h) in seen_titles or patches[h] in seen_patches:
            continue
        chosen.append(h)
        seen_titles.add(title(h))
        seen_patches.add(patches[h])
        if len(chosen) == 300:
            break
    repeat = {i: agent for agent, start in zip("ABC", [101, 201, 1])
              for i in rng.sample(range(start, start + 100), 20)}
    return chosen, repeat


def score_batch(args, predictions, human_path=None):
    tables = ROOT / "report/tables"
    if human_path:
        path = human_path
        expected = pd.read_csv(args.ast_dir / "review50.csv").commit_hash.tolist()
        sample = pd.read_csv(ROOT / "data/sample/commits.csv")
        canonical = random.Random(42).sample(sample.loc[~sample.is_merge, "commit_hash"].tolist(), 50)
        if expected != canonical:
            raise ValueError("人工复核清单与首版 50 条抽样不匹配")
        result = args.run_dir / "human50"
    else:
        path = tables / "table_intent_ai300.csv"
        commits = pd.read_csv(args.data_dir / "commits.csv")
        expected, repeat = draw(commits, args.ast_dir, tables)
        result = args.run_dir / "ai300"
    labels = pd.read_csv(path, keep_default_na=False)
    if not human_path:
        if (len(expected) != 300 or labels.commit_hash.tolist() != expected
                or labels.id.tolist() != list(range(1, 301))
                or labels.reviewer.tolist() != list("A" * 100 + "B" * 100 + "C" * 100)
                or labels.second_reviewer.tolist() != [repeat.get(i, "") for i in labels.id]
                or not labels.loc[labels.second_reviewer != "", "second_label"].isin(classify.TYPES).all()):
            raise ValueError("抽样或复读清单不一致，请核对输入快照")
        second = labels[labels.second_reviewer != ""]
        print("AI 复读一致", (second.review_type == second.second_label).sum(), "/", len(second))
    results = evaluate.score(predictions, labels, expected, models=MODELS)
    results["scores"] = results["scores"].rename(columns={"wins": "wins_vs_baseline", "losses": "losses_vs_baseline"})
    d = results["comparison"]
    a, b = d.ast == d.actual, d.intent == d.actual
    win, loss = int((~a & b).sum()), int((a & ~b).sum())
    m = win + loss
    prob = min(1., 2 * sum(comb(m, i) for i in range(min(win, loss) + 1)) / 2**m)
    paired = dict(n=len(d), m4=int(a.sum()), m5=int(b.sum()), win=win, loss=loss,
                  gain=(win - loss) / len(d), exact_p=prob)
    result.mkdir(parents=True, exist_ok=True)
    for name, frame in results.items():
        frame.to_csv(result / f"{name}.csv", index=False)
    (result / "paired.json").write_text(json.dumps(paired, indent=2), encoding="utf8")
    print(result.name, results["scores"].to_string(index=False), sep="\n")
    print("M4 → M5", paired)
    return results, labels


def report_tables(folder, human, blind, labels):
    """分别汇总开发样本与留出集。人工标签只与同一 SHA 的首次 AI 判断比较。"""
    d = human["comparison"].merge(labels[["commit_hash", "ai"]], validate="one_to_one")
    if len(d) != 50 or not d.ai.isin(classify.TYPES).all():
        raise ValueError("核对人机一致性需要完整的对应 AI 标签")
    if set(d.commit_hash) & set(blind["comparison"].commit_hash):
        raise ValueError("两批提交存在重叠")
    same = d.actual.eq(d.ai)
    chance = (d.actual.value_counts(normalize=True) * d.ai.value_counts(normalize=True)).sum()
    kappa = (same.mean() - chance) / (1 - chance) if chance < 1 else None
    agreement = pd.DataFrame([dict(n=len(d), agreed=same.sum(), agreement=same.mean(),
                                   expected_agreement=chance, cohen_kappa=kappa)])
    errors = d.loc[d.baseline.ne(d.actual) | d.intent.ne(d.actual),
                   ["commit_hash", "actual", "baseline", "ast", "intent", "intent_rule"]]
    tables = {"human_ai_agreement": agreement, "misclassification_cases": errors}
    for source, name in [("scores", "model_comparison"), ("per_class", "classification_metrics")]:
        tables[name] = pd.concat([human[source].assign(batch="human50"),
                                  blind[source].assign(batch="ai300")], ignore_index=True)
    for name, table in tables.items():
        write_metrics(table, folder / f"table_{name}.csv", list(table))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=DATA / "check-full")
    parser.add_argument("--ast-dir", type=Path, default=DATA / "evolution-full")
    parser.add_argument("--run-dir", type=Path, default=DATA / "intent-study/full")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--human50", type=Path, help="仅用 review50 页导出的完整人工标签评分")
    mode.add_argument("--tables-dir", type=Path, help="使用仓库内两份固定标注，分批评分并生成报告表")
    args = parser.parse_args()
    predictions = pd.read_csv(args.run_dir / "predictions.csv", keep_default_na=False)
    if (not pd.api.types.is_bool_dtype(predictions.is_merge) or not predictions.commit_hash.is_unique
            or not predictions[list(MODELS)].isin(classify.TYPES).all().all()):
        raise ValueError("预测表缺少有效的分类或合并标志")
    if args.tables_dir:
        path = ROOT / "report/tables/table_human_review50.csv"
        human, labels = score_batch(args, predictions, path)
        blind, _ = score_batch(args, predictions)
        report_tables(args.tables_dir, human, blind, labels)
    else:
        score_batch(args, predictions, args.human50)


if __name__ == "__main__":
    main()
