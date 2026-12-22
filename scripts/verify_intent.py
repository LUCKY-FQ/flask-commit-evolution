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
from src.analyze.run_intent import MODELS

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data/processed"
REPO = ROOT / "data/raw/flask"
REV = "49943b5a94413a530761350f04e896f76e8d620e"


def draw(commits, prior, tables):
    """抽样只用历史记录、旧清单和补丁，不依赖任何版本的预测。"""
    regular = commits.loc[~commits.is_merge, "commit_hash"]
    excluded = set(regular.iloc[:32])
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
    rng = random.Random(314159)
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=DATA / "check-full")
    parser.add_argument("--ast-dir", type=Path, default=DATA / "evolution-full")
    parser.add_argument("--run-dir", type=Path, default=DATA / "intent-study/full")
    parser.add_argument("--human50", type=Path, help="另用 review50 页导出的完整人工标签评分")
    args = parser.parse_args()
    tables = ROOT / "report/tables"
    if args.human50:
        path = args.human50
        expected = pd.read_csv(args.ast_dir / "review50.csv").commit_hash.tolist()
        result = args.run_dir / "human50"
    else:
        path = tables / "table_intent_ai300.csv"
        commits = pd.read_csv(args.data_dir / "commits.csv")
        expected, repeat = draw(commits, args.ast_dir, tables)
        result = args.run_dir / "ai300"
    labels = pd.read_csv(path, keep_default_na=False)
    if not args.human50:
        if (len(expected) != 300 or labels.commit_hash.tolist() != expected
                or labels.id.tolist() != list(range(1, 301))
                or labels.reviewer.tolist() != list("A"*100 + "B"*100 + "C"*100)
                or labels.second_reviewer.tolist() != [repeat.get(i, "") for i in labels.id]
                or not labels.loc[labels.second_reviewer != "", "second_label"].isin(classify.TYPES).all()):
            raise ValueError("抽样或复读清单不一致，请核对输入快照")
        second = labels[labels.second_reviewer != ""]
        print("AI 复读一致", (second.review_type == second.second_label).sum(), "/", len(second))
    predictions = pd.read_csv(args.run_dir / "predictions.csv", keep_default_na=False)
    results = evaluate.score(predictions, labels, expected, models=MODELS)
    results["scores"] = results["scores"].rename(columns={"wins": "wins_vs_baseline", "losses": "losses_vs_baseline"})
    d = results["comparison"]
    a, b = d.ast == d.actual, d.intent == d.actual
    win, loss = int((~a & b).sum()), int((a & ~b).sum())
    m = win + loss
    prob = min(1., 2 * sum(comb(m, i) for i in range(min(win, loss) + 1)) / 2**m)
    paired = dict(n=len(d), m4=int(a.sum()), m5=int(b.sum()), win=win, loss=loss,
                  gain=(win-loss)/len(d), exact_p=prob)
    result.mkdir(parents=True, exist_ok=True)
    for name, frame in results.items():
        frame.to_csv(result / f"{name}.csv", index=False)
    (result / "paired.json").write_text(json.dumps(paired, indent=2), encoding="utf8")
    print(results["scores"].to_string(index=False))
    print("M4 → M5", paired)


if __name__ == "__main__":
    main()
