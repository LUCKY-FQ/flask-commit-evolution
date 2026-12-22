"""月度提交量、代码增删与提交类型占比。"""

import pandas as pd
from matplotlib.ticker import MaxNLocator, PercentFormatter

from . import style
from .sample_metrics import UNCLASSIFIED


TYPE_COLORS = {
    "feat": "#15628C", "fix": "#BA552C", "docs": "#147B69", "test": "#765CA7",
    "refactor": "#5967A6", "chore": "#846137", "ci": "#B56F97", "other": "#4D6B78",
    UNCLASSIFIED: style.GRAY,
}


def plot_monthly(monthly, releases, output, source):
    fig, (volume, churn) = style.figure(2, sharex=True)
    volume.plot(monthly.index, monthly["commits"], color=style.BLUE, label="每月提交")
    volume.set_ylabel("提交数（次）")
    volume.yaxis.set_major_locator(MaxNLocator(integer=True))
    churn.plot(monthly.index, monthly["lines_added"], color=style.TEAL, label="新增")
    churn.plot(monthly.index, monthly["lines_deleted"], color=style.ORANGE, label="删除")
    churn.set_ylabel("变更量（行）")
    churn.set_xlabel("提交月份（UTC）")

    # 仅标注主要版本，避免把密集的补丁发布标签铺满横轴。
    major = releases.loc[
        releases["tag"].str.fullmatch(r"v?[1-9]\d*\.0\.0")
        & releases["release_date"].between(monthly.index[0], monthly.index[-1] + pd.offsets.MonthEnd(1))
    ]
    for row in major.itertuples(index=False):
        for axis in (volume, churn):
            axis.axvline(row.release_date, color=style.GRAY, linestyle="--", linewidth=0.85)
        volume.annotate(
            row.tag, (volume.convert_xunits(row.release_date), 0.82),
            xycoords=volume.get_xaxis_transform(),
            xytext=(4, 0), textcoords="offset points", fontsize=8, color="#384F62",
        )
    volume.legend(loc="upper right")
    churn.legend(loc="upper left", ncols=2)
    style.save(
        fig, output, "fig1_monthly_commits", "图 1　月度提交量与代码增删",
        f"{source}/commits.csv、releases.csv", "竖向虚线标记主要版本发布日期。",
    )


def plot_type_share(shares, output, source):
    fig, axis = style.figure()
    bottom = shares.iloc[:, 0].fillna(0) * 0
    for label in shares.columns[shares.fillna(0).gt(0).any()]:
        values = shares[label].fillna(0)
        axis.bar(
            shares.index, values, bottom=bottom, width=24,
            color=TYPE_COLORS[label], label=label,
        )
        bottom = bottom + values
    axis.set_ylim(0, 1.04)
    axis.yaxis.set_major_formatter(PercentFormatter(1))
    axis.set_xlabel("提交月份（UTC）")
    axis.set_ylabel("当月提交占比（%）")
    axis.legend(loc="lower left", bbox_to_anchor=(0, 1), ncols=5)
    style.save(
        fig, output, "fig2_type_share", "图 2　月度提交类型占比",
        f"{source}/commits.csv", "空白月份无提交。未分类来自空 commit_type，单独列示。",
    )
