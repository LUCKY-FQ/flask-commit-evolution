"""在 M7 冻结快照上复核趋势和产品源码变化。不读取盲评标签。"""
import argparse
import hashlib
import json
from pathlib import Path

import pandas as pd

from . import classify, metrics_common as common, robustness


def inputs(args):
    freeze = common.PROJECT_ROOT / "report/tables/triage_freeze.json"
    expected = json.loads(freeze.read_text(encoding="utf8"))["files"]["triage.csv"]
    if hashlib.sha256(args.predictions.read_bytes().replace(b"\r\n", b"\n")).hexdigest() != expected:
        raise ValueError("triage.csv 与 M7 冻结指纹不符")
    # 预测指纹不含日期、作者标记和文件行数，单独核验采集输入。
    for name, fingerprint in {
        "commits.csv": "c19bba3d2b369fd03318c011cb12ca87dff731a416516c01cf35cad04ba009fd",
        "file_changes.csv": "58855c2f36ceb809138fa276d749aac35148fab56d86be0df01e1b97ac4fe9e7",
    }.items():
        data = (args.data_dir / name).read_bytes().replace(b"\r\n", b"\n")
        if hashlib.sha256(data).hexdigest() != fingerprint:
            raise ValueError(f"{name} 与第四阶段固定输入不同，请核对采集版本和快照 49943b5")
    commits, changes, subjects = classify.load_inputs(args.data_dir, args.repo_dir)
    predictions = pd.read_csv(args.predictions, keep_default_na=False)
    rows = commits.merge(predictions, on=["commit_hash", "is_merge"], validate="one_to_one")
    if len(rows) != len(commits) or len(rows) != len(predictions) or set(rows.repo) != {"flask"}:
        raise ValueError("请使用与 M7 完全对应的 Flask 提交表")
    return rows, changes, subjects


def render(root, tables, subjects):
    selected = tables["shares"].query("freq != 'total'")
    evidence = tables["evidence"]
    cases = evidence.assign(title=evidence.commit_hash.map(subjects).fillna(""))
    cols = ["month", "commit_hash", "title", "baseline", "intent", "triage", "extra_checks"]
    solved = tables["conditions"].query("status in ('changed', 'equivalent')")
    bounds = tables["boundaries"][list(classify.TYPES)]
    directions = pd.DataFrame([(bounds > 0).sum(), (bounds < 0).sum(), (bounds == 0).sum()])
    change = tables["era_change"].query("cohort == 'regular'").set_index("model")
    intervals = tables["quarter_bootstrap"].query("model != 'M7-M2'").copy()
    intervals["delta"] = [change.loc[r.model, r.kind] for r in intervals.itertuples()]
    data = dict(types=classify.TYPES, shares=selected.round(8).to_dict("records"),
                bounds=directions.to_dict("list"), intervals=intervals.to_dict("records"),
                guards=solved.fillna("").to_dict("records"),
                cases=cases[cols].values.tolist())
    template = Path(__file__).with_name("phase4.html").read_text(encoding="utf8")
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", r"\u003c")
    (root / "compare.html").write_text(template.replace("__DATA__", payload), encoding="utf8")


def write(root, tables):
    for name, table in tables.items():
        common.write_metrics(table, root / f"{name}.csv", list(table))
        print(f"{name}: {len(table)}", flush=True)


def run(args):
    rows, changes, subjects = inputs(args)
    tables = robustness.analyze(rows)
    if not args.trends_only:
        from . import replay, source_evidence
        tables.update(source_evidence.analyze(args.repo_dir, rows, changes))
        tables["replay"], trace = replay.run(args.repo_dir, tables["conditions"])
    write(args.output_dir, tables)
    if not args.trends_only:
        (args.output_dir / "replay.txt").write_text(trace, encoding="utf8")
        render(args.output_dir, tables, subjects)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    classify.add_arguments(parser)
    root = common.DEFAULT_DATA_DIR
    parser.set_defaults(data_dir=root / "check-full", output_dir=root / "phase4")
    parser.add_argument("--predictions", type=common.resolve_path, default=root / "reliability/triage.csv")
    parser.add_argument("--trends-only", action="store_true")
    run(parser.parse_args())
