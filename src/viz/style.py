"""报告图件共享的中文字体、配色与导出规则。"""

from io import StringIO
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

from matplotlib import font_manager, pyplot as plt


BLUE = "#15628C"
TEAL = "#147B69"
ORANGE = "#BA552C"
PURPLE = "#765CA7"
GRAY = "#9BA6B1"
DPI = 300
FIGSIZE = (10, 5.6)
CHINESE_FONTS = (
    "Microsoft YaHei", "Noto Sans CJK SC", "Noto Sans SC",
    "Source Han Sans SC", "PingFang SC", "SimHei", "WenQuanYi Zen Hei",
)


def configure(font: Path | None = None):
    if font is not None:
        font_manager.fontManager.addfont(str(font))
        family = font_manager.FontProperties(fname=str(font)).get_name()
    else:
        available = {entry.name for entry in font_manager.fontManager.ttflist}
        family = next((name for name in CHINESE_FONTS if name in available), None)
        if family is None:
            raise ValueError("未找到中文字体。请安装 Noto Sans CJK SC，或用 --font 指定中文字体文件。")

    plt.rcParams.update({
        "font.family": [family, "DejaVu Sans"],
        "axes.unicode_minus": False,
        "font.size": 10,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.edgecolor": "#8F9CA9",
        "axes.labelcolor": "#243647",
        "axes.titlecolor": "#182D3E",
        "axes.axisbelow": True,
        "axes.grid": True,
        "axes.grid.axis": "y",
        "grid.color": "#DCE4EB",
        "grid.linewidth": 0.65,
        "legend.frameon": False,
        "figure.facecolor": "white",
        "svg.fonttype": "path",
        "svg.hashsalt": "flask-commit-evolution",
    })


def figure(rows=1, columns=1, **kwargs):
    return plt.subplots(rows, columns, figsize=FIGSIZE, layout="constrained", **kwargs)


def save(fig, output: Path, name: str, title: str, source: str, note: str):
    fig.suptitle(title, fontsize=17, fontweight="bold")
    fig.supxlabel(f"数据来源  {source}\n{note}", fontsize=8, color="#384F62")
    try:
        fig.savefig(output / f"{name}.png", dpi=DPI)
        svg = StringIO()
        fig.savefig(svg, format="svg", metadata={"Date": None})
        # Matplotlib 在路径坐标换行前会添加空格，统一消除生成文件的行尾空白。
        cleaned = "\n".join(line.rstrip(" \t") for line in svg.getvalue().splitlines()) + "\n"
        (output / f"{name}.svg").write_text(cleaned, encoding="utf-8", newline="\n")
    finally:
        plt.close(fig)
