"""核验 M6/M7 冻结预测，分开计算开发集、独立 AI 留出集及可选人工复核。"""
import argparse
import hashlib
import json
from math import comb
from pathlib import Path

import numpy as np
import pandas as pd

from scripts.verify_intent import DATA, REPO, ROOT, REV, draw
from src.analyze import classify, evaluate, review
from src.analyze.metrics_common import write_metrics
from src.analyze.reliability import GROUPS
from src.analyze.run_intent import MODELS as PRIOR

TABLES = ROOT / "report/tables"
SEED = 271828
NEXT_SEED = 161803
MODELS = (*PRIOR, "reliable", *("without_" + g for g in GROUPS))


def sample(args):
    commits = pd.read_csv(args.data_dir / "commits.csv")
    old = pd.read_csv(TABLES / "table_intent_ai300.csv").commit_hash.tolist()
    if draw(commits, args.ast_dir, TABLES)[0] != old:
        raise ValueError("旧评价集与快照不符")
    hashes, repeat = draw(commits, args.ast_dir, TABLES, extra=old, seed=SEED)
    if len(set(hashes)) != 300 or set(hashes) & set(old):
        raise ValueError("新旧清单重复或候选样本不足")
    if args.triage:
        first = pd.read_csv(TABLES / "table_reliability_ai300.csv")
        if hashes != first.commit_hash.tolist():
            raise ValueError("M6 评价样本不一致")
        hashes, repeat = draw(commits, args.ast_dir, TABLES, extra=old + hashes, seed=NEXT_SEED)
        if len(set(hashes)) != 300 or set(hashes) & set(old + first.commit_hash.tolist()):
            raise ValueError("M7 样本重复或不足")
    return pd.DataFrame(dict(id=range(1, 301), commit_hash=hashes, reviewer=list("A" * 100 + "B" * 100 + "C" * 100),
                             second_reviewer=[repeat.get(i, "") for i in range(1, 301)]))


def fingerprint(root, plan, triage=False):
    def digest(data):
        return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()

    files = [root / name for name in ("predictions.csv", "edits.csv")]
    files += [ROOT / "src/analyze" / (name + ".py") for name in
              ("reliability", "run_reliability", "edits", "signals", "intent", "enhance", "classify",
               "structure", "history", "matching", "ast_changes")]
    if triage:
        files += [ROOT / "src/analyze/triage.py", root / "triage.csv"]
    return dict(revision=REV, seed=NEXT_SEED if triage else SEED, plan=digest(plan.to_csv(index=False).encode()),
                files={p.name: digest(p.read_bytes()) for p in files})


def freeze(args, plan):
    out = args.run_dir / ("blind7" if args.triage else "blind")
    out.mkdir(parents=True, exist_ok=True)
    manifest = out / "freeze.json"
    if args.triage and not manifest.exists():
        from src.analyze.triage import predict

        _, changes, subjects = classify.load_inputs(args.data_dir, REPO)
        pred = pd.read_csv(args.run_dir / "predictions.csv", keep_default_na=False)
        result = predict(REPO, changes, subjects, pred)
        write_metrics(result, args.run_dir / "triage.csv", list(result))
    current = fingerprint(args.run_dir, plan, args.triage)
    if manifest.exists() and json.loads(manifest.read_text()) != current:
        raise ValueError("已有冻结结果不同，请改用新的实验目录")
    manifest.write_text(json.dumps(current, indent=2) + "\n", encoding="utf8")
    write_metrics(plan, out / "plan.csv", list(plan))
    template = plan[["commit_hash"]].assign(review_type="", notes="")
    batch = "triage300" if args.triage else "holdout300"
    if not (out / f"{batch}.csv").exists():
        write_metrics(template, out / f"{batch}.csv", list(template))
    elif pd.read_csv(out / f"{batch}.csv").commit_hash.tolist() != plan.commit_hash.tolist():
        raise ValueError("现有盲标清单不一致，请使用独立目录")
    review.render(out, batch, REPO)
    print("已冻结预测与抽样清单", manifest)


def validate_ai(labels, plan):
    if not labels[list(plan)].equals(plan):
        raise ValueError("SHA、顺序或复读分配与冻结清单不一致")
    second = plan.second_reviewer.ne("")
    for prefix, active in (("", plan.id.gt(0)), ("second_", second)):
        fields = [prefix + name for name in ("review_type", "confidence", "notes")]
        label, confidence, notes = (labels.loc[active, name] for name in fields)
        if (not label.isin(classify.TYPES).all() or not confidence.isin(["高", "中", "低"]).all()
                or notes.astype(str).str.strip().eq("").any() or labels.loc[~active, fields].ne("").any().any()):
            raise ValueError("盲标标签、置信度或理由缺失，或出现计划外复读")
    print("复读同类", labels.loc[second, "review_type"].eq(labels.loc[second, "second_review_type"]).sum(),
          "/", second.sum())


def paired(d, target, reference="intent"):
    a, b = d[reference].eq(d.actual), d[target].eq(d.actual)
    win, loss = int((~a & b).sum()), int((a & ~b).sum())
    n, m = len(d), win + loss
    prob = min(1., 2 * sum(comb(m, i) for i in range(min(win, loss) + 1)) / 2**m)
    # 对同一 SHA 的两版结果一起重采样，差值只有 +1、-1、0 三种。
    counts = np.random.default_rng(SEED).multinomial(n, [win/n, loss/n, (n-m)/n], size=20000)
    lo, hi = np.quantile((counts[:, 0] - counts[:, 1]) / n, [.025, .975])
    return dict(n=n, win=win, loss=loss, gain=(win-loss)/n, low=float(lo), high=float(hi), exact_p=prob)


def score(root, batch, pred, labels, expected):
    models = (*PRIOR, "reliable", "triage") if "triage" in pred else MODELS
    target = "triage" if "triage" in pred else "reliable"
    results = evaluate.score(pred, labels, expected, models=models)
    d = results["comparison"]
    scores = results["scores"].rename(columns={"wins": "wins_vs_m2", "losses": "losses_vs_m2"})
    scores["coverage"] = [d[m].ne("other").mean() for m in models]
    scores["changed_vs_m6"] = [d[m].ne(d.reliable).sum() for m in models]
    scores["accepted_agreement"] = [d.loc[d[m].ne("other"), m].eq(
        d.loc[d[m].ne("other"), "actual"]).mean() for m in models]
    results["scores"] = scores
    fields = ["commit_hash", "actual", "intent", "reliable", "rule", "second", "margin"]
    stats = paired(d, target)
    if target == "triage":
        fields += ["triage", "triage_rule", "review", "syntax"]
        stats["vs_m6"] = paired(d, target, "reliable")
        stats["review"] = int(d.review.sum())
        stats["errors_flagged"] = int((d.review & d.triage.ne(d.actual)).sum())
        stats["errors_total"] = int(d.triage.ne(d.actual).sum())
    results["errors"] = d.loc[d[target].ne(d.actual) | d.intent.ne(d.actual), fields]
    for name, frame in results.items():
        write_metrics(frame, root / batch / f"{name}.csv", list(frame))
    (root / batch / "paired.json").write_text(json.dumps(stats, indent=2) + "\n", encoding="utf8")
    print(batch, stats, scores[scores.model.isin(["intent", "reliable", "triage"])].to_string(index=False), sep="\n")
    return scores.assign(batch=batch)


def verify(args, plan):
    root = args.run_dir
    name = "triage" if args.triage else "reliability"
    manifest = json.loads((TABLES / f"{name}_freeze.json").read_text(encoding="utf8"))
    if fingerprint(root, plan, args.triage) != manifest:
        raise ValueError("预测、源码或抽样已变化，不能复用冻结评价")
    pred = pd.read_csv(root / ("triage.csv" if args.triage else "predictions.csv"), keep_default_na=False)
    if args.triage:
        root = root / "m7"
        queue = pred.loc[pred.review, ["commit_hash", "triage", "triage_rule", "rule", "second", "margin"]]
        write_metrics(queue, root / "review_queue.csv", list(queue))
        coverage = evaluate.coverage(pred, (*PRIOR, "reliable", "triage"))
        write_metrics(coverage, root / "coverage.csv", list(coverage))
    if args.human:
        labels = pd.read_csv(args.human, keep_default_na=False)
        if set(labels) - {"commit_hash", "review_type", "notes"} or not {"commit_hash", "review_type"} <= set(labels):
            raise ValueError("请提供独立填写的人工复核文件")
        score(root, "human_holdout", pred, labels, list(plan.commit_hash))
        return
    labels = pd.read_csv(TABLES / f"table_{name}_ai300.csv", keep_default_na=False)
    validate_ai(labels, plan)
    batches = [score(root, "ai_holdout", pred, labels, list(plan.commit_hash))]
    sources = [("human_dev", "human_review50", 50), ("ai_dev", "intent_ai300", 300)]
    if args.triage:
        sources.append(("m6_dev", "reliability_ai300", 300))
    for batch, source, size in sources:
        dev = pd.read_csv(TABLES / f"table_{source}.csv", keep_default_na=False)
        expected = (pd.read_csv(args.ast_dir / "review50.csv") if size == 50 else dev).commit_hash.tolist()
        if len(expected) != size or set(expected) & set(plan.commit_hash):
            raise ValueError("开发样本数量异常或与留出集重叠")
        batches.append(score(root, batch, pred, dev, expected))
    combined = pd.concat(batches, ignore_index=True)
    write_metrics(combined, root / f"table_{name}_scores.csv", list(combined))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=DATA / "check-full")
    parser.add_argument("--ast-dir", type=Path, default=DATA / "evolution-full")
    parser.add_argument("--run-dir", type=Path, default=DATA / "reliability")
    parser.add_argument("--triage", action="store_true", help="使用新增的 M7 与第二轮独立留出集")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--freeze", action="store_true")
    mode.add_argument("--human", type=Path, help="单独核对 300 条本人复核导出结果")
    args = parser.parse_args()
    plan = sample(args)
    if args.freeze:
        freeze(args, plan)
    else:
        verify(args, plan)


if __name__ == "__main__":
    main()
