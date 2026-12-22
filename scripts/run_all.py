"""One-command reproduction of collection, analysis, figures and appendix.

Typical use from the repository root::

    # Full pipeline: clone/update Flask, collect, clean, analyse and plot.
    python scripts/run_all.py

    # Verify the pipeline quickly on the tracked sample without network access.
    python scripts/run_all.py --data-dir data/sample

The full mode delegates to the module owners' existing command-line entry
points; this script only fixes their order and passes consistent paths.  The
sample mode writes all generated files below an ignored output directory and
does not overwrite the committed report artefacts.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_FULL_DATA_DIR = PROJECT_ROOT / "data" / "processed"
DEFAULT_REPORT_FIGURES = PROJECT_ROOT / "report" / "figures"
DEFAULT_REPORT_TABLES = PROJECT_ROOT / "report" / "tables"
CONFIG_PATH = PROJECT_ROOT / "config" / "repos.yaml"
BOTS_PATH = PROJECT_ROOT / "config" / "bots.yaml"
REQUIRED_DATA_FILES = ("commits.csv", "file_changes.csv", "releases.csv", "authors.csv")
FIGURE_NAMES = (
    "fig1_monthly_commits",
    "fig2_type_share",
    "fig3_contributor_concentration",
    "fig4_release_cadence",
    "fig5_contributor_distribution",
    "fig6_contributor_retention",
)


def _absolute(path: str | Path) -> Path:
    """Resolve a user-supplied path against the process working directory."""
    p = Path(path).expanduser()
    if not p.is_absolute():
        p = Path.cwd() / p
    return p.resolve()


def _require_data_dir(data_dir: Path) -> None:
    missing = [name for name in REQUIRED_DATA_FILES if not (data_dir / name).is_file()]
    if missing:
        raise FileNotFoundError(
            f"数据目录 {data_dir} 缺少数据契约文件：{', '.join(missing)}。"
            " 请先运行 python src/collect/run_collect.py（或传入 --skip-clone 复用克隆）。"
        )


def _run_step(label: str, cmd: list[str], *, cwd: Path, env: dict[str, str]) -> None:
    print(f"\n[run_all] {label}", flush=True)
    print("  " + " ".join(str(part) for part in cmd), flush=True)
    subprocess.run(cmd, cwd=str(cwd), env=env, check=True)


def _verify_outputs(
    output_dir: Path,
    metrics_dir: Path,
    figures_dir: Path,
    tables_dir: Path,
) -> None:
    expected = [
        output_dir / "commits_typed.csv",
        metrics_dir / "monthly_trends.csv",
        metrics_dir / "quarterly_trends.csv",
        metrics_dir / "type_share.csv",
        metrics_dir / "quarterly_type_share.csv",
        metrics_dir / "contributors.csv",
        metrics_dir / "contributors_yearly.csv",
        metrics_dir / "bus_factor.csv",
        metrics_dir / "release_metrics.csv",
        metrics_dir / "release_anomalies.csv",
        tables_dir / "table_commit_types.csv",
        tables_dir / "annual_activity.csv",
        tables_dir / "top_contributors.csv",
        tables_dir / "release_windows.csv",
        tables_dir / "contribution_appendix.csv",
    ]
    for name in FIGURE_NAMES:
        expected.extend([figures_dir / f"{name}.png", figures_dir / f"{name}.svg"])
    missing = [str(path) for path in expected if not path.is_file() or path.stat().st_size == 0]
    if missing:
        raise RuntimeError("运行结束但缺少输出文件：\n" + "\n".join(missing))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="已有的数据契约目录（如 data/sample）；给出时跳过采集",
    )
    parser.add_argument(
        "--skip-collect",
        action="store_true",
        help="全量模式跳过采集，直接分析已有的 data/processed",
    )
    parser.add_argument(
        "--skip-clone",
        action="store_true",
        help="全量采集时复用 data/raw/flask，不访问网络",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="分析输出根目录（默认全量 data/processed；样本为 data/processed/<名称>-run）",
    )
    parser.add_argument("--figures-dir", type=Path, default=None, help="图件输出目录")
    parser.add_argument("--tables-dir", type=Path, default=None, help="报告表输出目录")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["MPLBACKEND"] = "Agg"
    python = sys.executable

    collect = args.data_dir is None and not args.skip_collect
    if args.data_dir is None:
        data_dir = DEFAULT_FULL_DATA_DIR
        full_mode = True
    else:
        data_dir = _absolute(args.data_dir)
        full_mode = False

    if collect:
        collect_cmd = [python, str(PROJECT_ROOT / "src" / "collect" / "run_collect.py")]
        if args.skip_clone:
            collect_cmd.append("--skip-clone")
        _run_step("1/5 采集、清洗与样本生成", collect_cmd, cwd=PROJECT_ROOT, env=env)

    _require_data_dir(data_dir)

    if args.output_dir is not None:
        output_dir = _absolute(args.output_dir)
    elif full_mode or data_dir == DEFAULT_FULL_DATA_DIR:
        output_dir = DEFAULT_FULL_DATA_DIR
    else:
        # Sample/other directories are read-only inputs; keep generated files
        # under the ignored processed directory.
        output_dir = PROJECT_ROOT / "data" / "processed" / f"{data_dir.name}-run"
    metrics_dir = output_dir / "metrics"
    uses_default_report = output_dir == DEFAULT_FULL_DATA_DIR and data_dir == DEFAULT_FULL_DATA_DIR

    figures_dir = (
        _absolute(args.figures_dir)
        if args.figures_dir is not None
        else (DEFAULT_REPORT_FIGURES if uses_default_report else output_dir / "figures")
    )
    tables_dir = (
        _absolute(args.tables_dir)
        if args.tables_dir is not None
        else (DEFAULT_REPORT_TABLES if uses_default_report else output_dir / "tables")
    )

    print("[run_all] 计划：")
    print(f"  数据目录   {data_dir}")
    print(f"  分析输出   {output_dir}")
    print(f"  图件目录   {figures_dir}")
    print(f"  表格目录   {tables_dir}")
    print(f"  采集阶段   {'执行' if collect else '跳过'}")

    _run_step(
        "2/5 提交分类与月/季趋势（B）",
        [
            python,
            "-m",
            "src.analyze.trends",
            "--data-dir",
            str(data_dir),
            "--output-dir",
            str(output_dir),
            "--tables-dir",
            str(tables_dir),
            "--config",
            str(CONFIG_PATH),
        ],
        cwd=PROJECT_ROOT,
        env=env,
    )
    _run_step(
        "3/5 贡献者、bus factor 与发布节奏（C）",
        [
            python,
            "-m",
            "src.analyze.run_contributors_releases",
            "--data-dir",
            str(data_dir),
            "--out-dir",
            str(metrics_dir),
            "--config",
            str(CONFIG_PATH),
            "--bots-config",
            str(BOTS_PATH),
        ],
        cwd=PROJECT_ROOT,
        env=env,
    )
    _run_step(
        "4/5 报告图件与汇总表（D）",
        [
            python,
            "-m",
            "src.viz.make_all",
            "--data-dir",
            str(data_dir),
            "--metrics-dir",
            str(metrics_dir),
            "--figures-dir",
            str(figures_dir),
            "--tables-dir",
            str(tables_dir),
            "--config",
            str(CONFIG_PATH),
        ],
        cwd=PROJECT_ROOT,
        env=env,
    )
    _run_step(
        "5/5 贡献附录（git shortlog）",
        [
            python,
            str(PROJECT_ROOT / "scripts" / "export_contributions.py"),
            "--repo",
            str(PROJECT_ROOT),
            "--output",
            str(tables_dir / "contribution_appendix.csv"),
        ],
        cwd=PROJECT_ROOT,
        env=env,
    )
    _verify_outputs(output_dir, metrics_dir, figures_dir, tables_dir)
    print("\n[run_all] 全部阶段完成，输出文件已核验。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
