"""贡献者集中度、提交分布与 12 个月留存。"""

from matplotlib.ticker import MaxNLocator, PercentFormatter

from . import style


def plot_concentration(metrics, output, source):
    fig, (share, bus) = style.figure(2, sharex=True)
    share.plot(metrics.index, metrics["top5"], marker=".", color=style.TEAL, label="前 5 名")
    share.plot(metrics.index, metrics["top1"], marker=".", color=style.BLUE, label="第 1 名")
    share.set_ylim(0, 1.10)
    share.yaxis.set_major_formatter(PercentFormatter(1))
    share.set_ylabel("提交占比（%）")
    share.legend(loc="lower left", ncols=2)
    bus.plot(metrics.index, metrics["bus80"], marker=".", color=style.ORANGE, label="覆盖 80%")
    bus.plot(metrics.index, metrics["bus50"], marker=".", color=style.PURPLE, label="覆盖 50%")
    bus.set_ylim(bottom=0)
    bus.yaxis.set_major_locator(MaxNLocator(integer=True))
    bus.set_ylabel("巴士系数（人）")
    bus.set_xlabel("提交月份（UTC）")
    bus.legend(loc="upper left", ncols=2)
    style.save(
        fig, output, "fig3_contributor_concentration", "图 3　核心贡献者占比与巴士系数",
        f"{source}/commits.csv", "巴士系数为达到相应提交覆盖率所需的最少人数。无提交月份留空。",
    )


def plot_author_distribution(totals, output, source):
    fig, (rank, top) = style.figure(1, 2, width_ratios=(1.05, 1))
    rank.plot(range(1, len(totals) + 1), totals["commits"], color=style.BLUE, marker=".", label="全部作者")
    rank.set_xscale("log")
    rank.set_yscale("log")
    rank.set_xlabel("作者排名（对数）")
    rank.set_ylabel("提交数（次，对数）")
    rank.legend(loc="upper right")

    leaders = totals.head(10).iloc[::-1]
    top.barh(range(len(leaders)), leaders["commits"], color=style.TEAL, label="前 10 名")
    top.set_yticks(range(len(leaders)), leaders["canonical_name"])
    top.set_xlabel("提交数（次）")
    top.set_ylabel("作者")
    top.xaxis.set_major_locator(MaxNLocator(integer=True))
    top.legend(loc="lower right")
    style.save(
        fig, output, "fig5_contributor_distribution", "图 5　贡献者长尾与头部排名",
        f"{source}/commits.csv、authors.csv", "按归一化作者 ID 汇总提交数。",
    )


def plot_retention(cohorts, output, source):
    fig, axis = style.figure()
    eligible = cohorts.loc[cohorts["eligible"] > 0]
    axis.bar(eligible.index, eligible["retention"], color=style.TEAL, label="12 个月内再次提交")
    for year, row in eligible.iterrows():
        axis.annotate(
            f'{int(row["retained"])}/{int(row["eligible"])}', (year, row["retention"]),
            xytext=(0, 4), textcoords="offset points", ha="center", fontsize=8,
        )
    axis.set_ylim(0, 1.12)
    axis.xaxis.set_major_locator(MaxNLocator(integer=True))
    axis.yaxis.set_major_formatter(PercentFormatter(1))
    axis.set_xlabel("首次观测提交年份（UTC）")
    axis.set_ylabel("留存率（%）")
    axis.legend(loc="upper right")
    style.save(
        fig, output, "fig6_contributor_retention", "图 6　新贡献者 12 个月留存",
        f"{source}/commits.csv", "标签为留存人数 / 可完整观察 12 个月的人数。首次提交以输入数据的观测为准。",
    )
