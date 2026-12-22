"""B 模块的分类冲突和跨月汇总边界。"""
import pandas as pd

from src.analyze.classify import classify
from src.analyze.trends import aggregate


def test_classification_priority():
    assert classify("Fix typo", {"docs"}, True) == "other"
    assert classify("Fix regression", {"test"}, False) == "test"
    assert classify("Add a feature", {"source", "docs"}, False) == "feat"
    assert classify("Do not allow invalid input", {"source"}, False) == "fix"
    assert classify("", {"source"}, False) == "other"


def test_quarter_uses_raw_commits_and_months_include_gaps():
    commits = pd.DataFrame({
        "_date": pd.to_datetime(["2026-01-02", "2026-03-01", "2026-03-02"]),
        "commit_hash": ["a", "b", "c"],
        "author_id": ["one", "one", "two"],
        "commit_type": ["fix", "feat", "other"],
        "is_merge": [False, False, True],
        "lines_added": [2, 3, 4],
        "lines_deleted": [0, 1, 0],
    })
    monthly, shares = aggregate(commits, "M", "2026-01", "2026-03")
    assert monthly.commits.tolist() == [1, 0, 2]
    assert shares.month.tolist() == [monthly.month[0], monthly.month[2]]
    assert shares.drop(columns="month").sum(axis=1).eq(1).all()
    quarterly, shares = aggregate(commits, "Q", "2026-01", "2026-03")
    assert quarterly.active_authors[0] == 2
    assert quarterly.lines_added[0] == 9
    assert quarterly.merge_share[0] == shares.fix[0] == 1 / 3
