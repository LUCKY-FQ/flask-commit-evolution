"""版本发布间隔与每个发布窗口的提交量。"""

from matplotlib.ticker import MaxNLocator

from . import style


def plot_release_cadence(releases, output, source):
    fig, (gap, activity) = style.figure(2, sharex=True)
    slots = releases.index
    gap.bar(slots, releases["interval_days"], color=style.BLUE, label="距前一标签")
    activity.bar(slots, releases["commits"], color=style.TEAL, label="窗口内提交")
    gap.set_ylabel("发布间隔（天）")
    activity.set_ylabel("提交数（次）")
    activity.set_xlabel("发布标签（按 UTC 日期排序）")
    gap.yaxis.set_major_locator(MaxNLocator(integer=True))
    activity.yaxis.set_major_locator(MaxNLocator(integer=True))
    gap.legend(loc="upper right")
    activity.legend(loc="upper right")

    if len(slots):
        tick_step = max(1, (len(slots) + 10) // 11)
        ticks = sorted(set(slots[::tick_step]) | {slots[-1]})
        activity.set_xticks(ticks, releases.loc[ticks, "tag"], rotation=30, ha="right")
    style.save(
        fig, output, "fig4_release_cadence", "图 4　版本发布间隔与版本间活跃度",
        f"{source}/releases.csv、commits.csv",
        "窗口按 UTC 日期左开右闭。首个标签无前置窗口，同日标签间隔为 0 天。",
    )
