"""固定提交集合，比较不同分类方法下 Flask 的维护活动构成。"""
from itertools import combinations

import numpy as np
import pandas as pd

from .classify import TYPES
from .metrics_common import DEFAULT_BOTS_CONFIG, bot_mask, load_bots_config

MODELS = {"M2": "baseline", "M5": "intent", "M7": "triage"}
ERAS = ("2010–2015", "2016–2020", "2021–2026")


def periods(dates):
    return {
        "month": dates.dt.to_period("M").astype(str),
        "quarter": dates.dt.to_period("Q").astype(str),
        "year": dates.dt.year.astype(str),
        "era": pd.cut(dates.dt.year, [2009, 2015, 2020, 2026], labels=ERAS).astype(str),
        "total": pd.Series("all", index=dates.index),
    }


def distributions(rows, cohort):
    """直接计数，每行保留实际分母。仅列出活跃期。"""
    frames = []
    for freq, key in periods(rows["_date"]).items():
        for model, column in MODELS.items():
            counts = pd.crosstab(key, rows[column]).reindex(columns=TYPES, fill_value=0)
            n = counts.sum(axis=1)
            frames.append(counts.div(n, axis=0).assign(
                cohort=cohort, freq=freq, model=model, n=n).rename_axis("period").reset_index())
    return pd.concat(frames, ignore_index=True)[["cohort", "freq", "period", "model", "n", *TYPES]]


def sensitivity(shares):
    """TV 是八类占比差绝对值之和的一半。保留并列首位。"""
    frames = []
    index = ["cohort", "freq", "period", "n"]
    for a, b in combinations(MODELS, 2):
        left, right = (shares.loc[shares.model == m].set_index(index)[list(TYPES)] for m in (a, b))
        if not left.index.equals(right.index):
            raise ValueError("比较模型的分母不一致")
        delta = right - left

        def leaders(table):
            return table.eq(table.max(axis=1), axis=0).apply(lambda r: "|".join(r.index[r]), axis=1)

        frames.append(delta.assign(pair=f"{a}-{b}", tv=delta.abs().sum(axis=1) / 2,
                                   first=leaders(left), second=leaders(right)).reset_index())
    return pd.concat(frames, ignore_index=True)[[*index, "pair", "tv", "first", "second", *TYPES]]


def boundary_checks(cohorts):
    """前段终年与后段起年各平移一年。中间年份不参加端点比较。"""
    records = []
    for name, rows in cohorts.items():
        year = rows["_date"].dt.year
        for model, col in MODELS.items():
            counts = pd.crosstab(year, rows[col]).reindex(columns=TYPES, fill_value=0)
            for end in (2014, 2015, 2016):
                for start in (2020, 2021, 2022):
                    a, b = counts.loc[:end].sum(), counts.loc[start:].sum()
                    delta = b / b.sum() - a / a.sum()
                    records.append(dict(cohort=name, model=model, early_end=end, late_start=start,
                                        early_n=a.sum(), late_n=b.sum(), **delta))
    return pd.DataFrame(records)


def quarter_bootstrap(regular, repeats=5000):
    """按季度整块有放回抽样。三法共用抽样索引，比例按提交数加权。"""
    rng = np.random.default_rng(49943)
    quarter = regular["_date"].dt.to_period("Q")
    samples = []
    for part in (quarter.dt.year <= 2015, quarter.dt.year >= 2021):
        q = quarter[part]
        periods = pd.period_range(q.min(), q.max(), freq="Q")
        index = rng.integers(len(periods), size=(repeats, len(periods)))
        draws = []
        for col in MODELS.values():
            counts = pd.crosstab(q, regular.loc[part, col]).reindex(
                index=periods, columns=TYPES, fill_value=0).to_numpy()
            total = counts[index].sum(axis=1)
            draws.append(total / total.sum(axis=1, keepdims=True))
        samples.append(np.stack(draws, axis=1))
    delta = samples[1] - samples[0]
    series = {m: delta[:, i] for i, m in enumerate(MODELS)}
    series["M7-M2"] = series["M7"] - series["M2"]
    records = []
    for name, values in series.items():
        for kind, (lo, mid, hi) in zip(TYPES, np.quantile(values, [.025, .5, .975], axis=0).T):
            records.append(dict(model=name, kind=kind, draws=repeats, low=lo, median=mid, high=hi))
    return pd.DataFrame(records)


def analyze(rows):
    regular = rows.loc[~rows.is_merge]
    known = regular[list(MODELS.values())].ne("other").all(axis=1)
    cohorts = {
        "all": rows,
        "regular": regular,
        "no_review": regular.loc[~regular.review],
        "common_known": regular.loc[known],
        "no_bot": regular.loc[~bot_mask(regular, load_bots_config(DEFAULT_BOTS_CONFIG))],
        "full_years": regular.loc[regular["_date"].dt.year.between(2011, 2025)],
    }
    shares = pd.concat([distributions(group, name) for name, group in cohorts.items()
                        if not group.empty], ignore_index=True)
    eras = shares.loc[shares.freq == "era"].set_index(["period", "cohort", "model"])
    early, late = (eras.xs(era) for era in ERAS[::2])
    change = (late[list(TYPES)] - early[list(TYPES)]).assign(
        early_n=early.n, late_n=late.n).reset_index()
    flows = []
    for a, b in combinations(MODELS, 2):
        counts = regular.groupby([periods(regular["_date"])["era"], MODELS[a], MODELS[b]]).size()
        flows.append(counts.rename_axis(["era", "before", "after"]).reset_index(
            name="n").assign(pair=f"{a}-{b}"))
    return dict(shares=shares, sensitivity=sensitivity(shares), era_change=change,
                transitions=pd.concat(flows, ignore_index=True), boundaries=boundary_checks(cohorts),
                quarter_bootstrap=quarter_bootstrap(regular))
