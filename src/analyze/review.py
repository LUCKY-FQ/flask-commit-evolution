"""为人工复核生成离线页面，页面不包含任何模型预测。"""
import argparse
import json
import re
import subprocess
from pathlib import Path

import pandas as pd

from .classify import DEFAULT_REPO, TYPES


def render(root, batch, repo):
    hashes = pd.read_csv(root / f"{batch}.csv").commit_hash.tolist()
    if not hashes or not all(re.fullmatch("[0-9a-f]{40}", h) for h in hashes):
        raise ValueError("抽查清单必须使用完整 SHA")
    cmd = ["git", "-C", str(repo), "log", "--stdin", "--no-walk=unsorted", "--root",
           "--no-ext-diff", "--no-textconv", "--format=%x1e%H%x00%s%x00", "-p", "-U2"]
    raw = subprocess.check_output(cmd, input=("\n".join(hashes) + "\n").encode())
    records = {}
    for block in raw.decode("utf-8", "replace").split("\x1e")[1:]:
        sha, title, patch = block.split("\0", 2)
        records[sha] = [sha, title, patch.strip()]
    data = {"batch": batch, "types": TYPES, "rows": [records[h] for h in hashes]}
    template = Path(__file__).with_name("review.html").read_text(encoding="utf-8")
    # 历史标题和 diff 仅作纯文本展示，不能闭合 script 标签。
    payload = json.dumps(data, ensure_ascii=False).replace("<", r"\u003c")
    (root / f"{batch}.html").write_text(template.replace("__REVIEW_DATA__", payload), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_dir", type=Path)
    parser.add_argument("--repo-dir", type=Path, default=DEFAULT_REPO)
    args = parser.parse_args()
    for batch in ("review50", "holdout150"):
        if (args.run_dir / f"{batch}.csv").exists():
            render(args.run_dir, batch, args.repo_dir)
