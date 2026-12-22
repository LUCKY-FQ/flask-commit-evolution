"""从同一批次的结构表与采集表生成论文可复核的摘要。"""
import argparse
import json
from pathlib import Path

import pandas as pd

from .metrics_common import write_metrics
from .run_evolution import checksum


def study(root: Path, source: Path):
    manifest = json.loads((root / "ast_manifest.json").read_text(encoding="utf-8"))
    if checksum(source / "file_changes.csv") != manifest["inputs"]["file_changes.csv"]:
        raise ValueError("文件变更表和本次实验不匹配")
    if any(checksum(root / k) != manifest["outputs"][k] for k in ("structure.csv", "events.csv")):
        raise ValueError("结构表或事件表已变化，请重新生成实验")
    commits = pd.read_csv(root / "commits_typed.csv")
    data = commits.merge(pd.read_csv(root / "structure.csv"), on="commit_hash", validate="one_to_one")
    if len(data) != len(commits):
        raise ValueError("提交与结构表未完全对齐")
    paths = pd.read_csv(source / "file_changes.csv")
    py = paths.loc[paths.file_path.str.endswith(".py")]
    churn = py.groupby("commit_hash")[["lines_added", "lines_deleted"]].sum().sum(axis=1)
    data["py_churn"] = data.commit_hash.map(churn).fillna(0).astype(int)
    data["edits"] = data.added + data.deleted + data.modified
    regular = data.loc[~data.is_merge & data.parse_status.isin(["native", "legacy"])]
    events = pd.read_csv(root / "events.csv")
    candidates = events.loc[events.commit_hash.isin(regular.commit_hash) & events.kind.eq("move_candidate")]
    sensitivity = []
    for threshold in (0.80, 0.85, 0.90, 0.95, 1.00):
        kept = candidates.loc[candidates.similarity >= threshold]
        sensitivity.append((threshold, len(kept), kept.commit_hash.nunique()))
    top = regular.nlargest(5, "py_churn")
    # 普通提交与整次合并的两种观察范围，合并行仅在案例表中出现。
    sansio = data.loc[data.commit_hash.str.startswith(("0ec7f713", "1d8b53f7"))]
    cases = pd.concat([top, sansio]).drop_duplicates("commit_hash")
    rows = []
    for name, part in [
        ("all", regular),
        ("native", regular.loc[regular.parse_status == "native"]),
        ("without_top5", regular.drop(index=top.index)),
    ]:
        # 先求平均秩，再计算 Pearson，等价于含并列值的 Spearman，无需 SciPy。
        rho = part.py_churn.rank().corr(part.edits.rank()) if len(part) > 1 and (
            part.py_churn.nunique() > 1 and part.edits.nunique() > 1
        ) else None
        rows.append((name, len(part), part.py_churn.sum(), part.edits.sum(), part.moved.sum(),
                     part.moved.gt(0).sum(), part.relocated_defs.sum(), part.blob_disambiguated.sum(), rho))
    effect = pd.DataFrame(rows, columns=[
        "population", "commits", "py_churn", "edits", "moves", "commits_with_moves",
        "relocated_defs", "blob_disambiguated", "spearman",
    ])
    return {
        "ast_effect": effect,
        "ast_thresholds": pd.DataFrame(sensitivity, columns=["min_dice", "candidates", "commits"]),
        "ast_cases": cases[["commit_hash", "is_merge", "py_churn", "edits", "moved", "move_candidate",
                           "rename_candidate", "signature_changes", "base_changes", "python_files", "unchanged_ast_files"]],
        "ast_coverage": pd.read_csv(root / "coverage.csv"),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_dir", type=Path)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--tables-dir", type=Path)
    args = parser.parse_args()
    for name, table in study(args.run_dir, args.data_dir).items():
        folder = args.tables_dir or args.run_dir / "tables"
        write_metrics(table, folder / f"table_{name}.csv", list(table))
        print(table.to_string(index=False))
