# 开源项目提交历史演化分析——以 Flask 为例

《开源软件基础》课程大作业。以 GitHub 仓库 [pallets/flask](https://github.com/pallets/flask) 为唯一分析对象，基于其 Git 提交历史，统计并解释项目在提交活动、维护重心、贡献者结构与发布节奏等方面的演化特征。

- 数据截止日：2026-11-30（含当天），时间统一使用 UTC
- 技术栈：Python 3.11、PyDriller、GitPython、pandas、matplotlib、pytest、GitHub Actions
- 数据契约：[docs/data_dictionary.md](docs/data_dictionary.md)
- 统稿报告：[report/final_report.md](report/final_report.md)（Word 版：[report/开源项目提交历史演化分析_Flask.docx](report/开源项目提交历史演化分析_Flask.docx)）
- 专题方法与扩展结果：[report/commit_evolution.md](report/commit_evolution.md)、[report/figures/README_figures.md](report/figures/README_figures.md)

## 小组成员与分工

| 代号 | 姓名 | 学号 | GitHub 账号 | 负责模块 | 代码目录 |
|---|---|---|---|---|---|
| A（组长） | 来思奇 | 20242081642 | [@LUCKY-FQ](https://github.com/LUCKY-FQ) | 数据采集与预处理、仓库整合、报告统稿 | `src/collect/`、`config/`、`report/` |
| B | 陈旭阳 | 20242081551 | [@Madokamaes](https://github.com/Madokamaes) | 提交分类与时间趋势 | `src/analyze/classify.py`、`trends.py` |
| C | 史家辉 | 20242081630 | [@fulatin](https://github.com/fulatin) | 贡献者结构与发布节奏 | `src/analyze/contributors.py`、`releases.py` |
| D | 吴昊沅 | 20242081305 | [@chicm520](https://github.com/chicm520) | 可视化与图表生成 | `src/viz/`、`report/figures/` |
| E | 赵昶欢 | 20242081270 | [@zch-r](https://github.com/zch-r) | 测试与复现 | `tests/`、`scripts/`、`.github/workflows/` |

## 仓库结构

```text
config/                 项目配置：仓库地址、时间窗口、bot 名单、作者别名
src/collect/            采集与预处理（A）
src/analyze/            提交分类、趋势指标、贡献者与发布指标（B、C）
src/viz/                图表与汇总表脚本（D）
tests/                  单元测试、数据契约测试与端到端测试（E）
scripts/                run_all.py、export_contributions.py、make_fixture_repo.py（E）
.github/workflows/ci.yml  GitHub Actions 持续集成（E）
data/raw/               原始克隆（不入库）
data/processed/         处理后数据与指标（脚本生成，不入库）
data/sample/            小样本（入库，供测试与演示）
report/                 报告源文件、figures/、tables/ 与贡献附录（A 统稿）
Makefile、requirements.txt、README.md  一键复现、锁定依赖与说明（E）
```

## 环境搭建

在仓库根目录打开 PowerShell（以下命令已在 Windows + Python 3.11 验证）：

```powershell
python -m venv .venv
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Linux / macOS 可用 `python -m venv .venv && source .venv/bin/activate`。`requirements.txt` 已锁定直接依赖及其传递依赖的精确版本。Linux 上重绘图件还需中文字体（例如 Ubuntu 的 `fonts-noto-cjk`）；CI 已安装该字体。

## 快速开始：一条命令复现

激活虚拟环境后，在仓库根目录执行：

```powershell
# 全量：更新 Flask 克隆 -> 提取 -> 清洗 -> 样本 -> B/C 指标 -> D 图件/汇总表 -> 贡献附录
python scripts/run_all.py

# 或（已激活环境且有 make 时）
make all
```

全量模式默认读写 `data/raw/`、`data/processed/`，并把六张图的 PNG/SVG 写回 `report/figures/`、把报告表写回 `report/tables/`。已有 `data/raw/flask` 克隆时可加 `--skip-clone` 避免再次联网；已有完整 `data/processed/` 时会直接分析现有数据，用 `--skip-collect`。

```powershell
# 用已入库的 300 条样本快速验证整条流水线（不联网，不覆盖报告产物）
python scripts/run_all.py --data-dir data/sample
# 等价于：make sample（输出在 data/processed/sample-run/）
```

`scripts/run_all.py` 依次调用各模块负责人已经验收的入口：

| 阶段 | 入口 | 主要输出 |
|---|---|---|
| 1 采集、清洗、抽样（A） | `src/collect/run_collect.py` | `data/processed/{commits,file_changes,releases,authors}.csv`、`data/sample/` |
| 2 分类与趋势（B） | `src/analyze/trends.py` | `commits_typed.csv`、`metrics/monthly_trends.csv`、`type_share.csv` 等 |
| 3 贡献者与发布（C） | `src/analyze/run_contributors_releases.py` | `metrics/contributors.csv`、`bus_factor.csv`、`release_metrics.csv` 等 |
| 4 图件与汇总表（D） | `src/viz/make_all.py` | `report/figures/` 6 组 PNG+SVG、`report/tables/` 汇总表 |
| 5 贡献附录（E） | `scripts/export_contributions.py` | `report/tables/contribution_appendix.csv` |

全量默认模式结束后脚本会核验上述输出非空。样本模式把全部生成物放入 `data/processed/sample-run/`，包括 `figures/`、`tables/` 与 `metrics/`，不会改写已提交的报告文件。

## 测试、合成夹具与 CI

```powershell
# 运行完整 pytest（单元、数据契约、合成 Git 仓库与一条命令端到端）
python -m pytest -q
# 等价于：make test

# 只生成可重复的合成 Git 仓库（机器人、合并、多邮箱同一作者、空消息、轻量/附注标签）
python scripts/make_fixture_repo.py --dest data/processed/fixture_repo --force
```

测试分布：

- `tests/test_collect.py`：采集公共工具、合成仓库提取/清洗、时间窗口、多邮箱作者归一化、抽样确定性，以及 `data/sample/` 的字段类型、日期上界、布尔值与作者/提交外键。
- `tests/test_analyze.py`：分类优先级与空消息/合并/bot 边界、月季连续性与占比合计、bus factor 整数边界、贡献者核心数一致性、发布窗口左开右闭与同日零间隔、样本指标与文档数字核对。
- `tests/test_viz.py`：零值月份、留存与发布窗口辅助指标、汇总表、图件为 300 dpi PNG + SVG、样本端到端图件。
- `tests/test_pipeline.py`：`run_all.py` 输出清单、`commits_typed.csv` 列不变、贡献附录与 `git shortlog -sn --no-merges` 一致。
- 另有 B 模块的 `test_commit_trends.py`、`test_evolution.py`、`test_intent.py`、`test_reliability.py`、`test_phase4.py`。其中需要可选依赖 `z3-solver` / `libcst` 的 4 条测试在只装核心 `requirements.txt` 时自动跳过；完整扩展实验依赖见 `requirements-phase4.txt`。

`.github/workflows/ci.yml` 在推送到 `main`、`feat/**`、`test/**` 以及向 `main` 提 PR 时自动运行：安装锁定依赖与中文字体，编译检查，`pytest -q -rs`，并再次执行样本模式的一键复现、上传样本图表。CI 检出完整 Git 历史，因而能核对贡献附录。

## 贡献附录与报告

```powershell
python scripts/export_contributions.py
# 默认：report/tables/contribution_appendix.csv（列：rank, author, commits, share）
```

附录脚本等价于在当前 `HEAD` 执行 `git shortlog -sn --no-merges`（非终端环境下 Git 需要显式给出 `HEAD`），只统计非合并提交，按提交数降序排列；`share` 为六位小数占比。统稿终稿与 Word 版分别为 [report/final_report.md](report/final_report.md)、[report/开源项目提交历史演化分析_Flask.docx](report/开源项目提交历史演化分析_Flask.docx)；B 的专题方法与扩展结果、D 的图表核对清单见 [report/commit_evolution.md](report/commit_evolution.md)、[report/figures/README_figures.md](report/figures/README_figures.md)。

数据文件约定（12/22 冻结）见 [docs/data_dictionary.md](docs/data_dictionary.md)：`commits.csv`、`file_changes.csv`、`releases.csv`、`authors.csv` 以及 `metrics/*.csv`。任何 CSV 结果均由脚本重新生成，不提交 `data/raw/`、`data/processed/` 与虚拟环境。

## 分模块复现与扩展实验

各模块的详细口径与单独命令见 [docs/commit_trends.md](docs/commit_trends.md)、[docs/contributors_releases_metrics.md](docs/contributors_releases_metrics.md)、[report/figures/README_figures.md](report/figures/README_figures.md)。B 的 AST/意图/稳健性扩展实验不属于默认 `run_all.py` 主流程，单独复现见 [docs/ast_analysis.md](docs/ast_analysis.md)、[docs/intent.md](docs/intent.md)、[docs/reliability.md](docs/reliability.md)、[docs/phase4.md](docs/phase4.md)。

## 协作约定

1. `main` 受保护，不直接推送；每人从 `main` 切自己的功能分支（`feat/collect`、`feat/classify`、`feat/contributors`、`feat/viz`、`test/e2e`），完成后提 PR，至少一名成员评审后合并。
2. 提交信息使用“类型(模块): 说明”，如 `test(analyze): 补充分类器边界用例`、`docs(report): 完成测试章节`。
3. PR 描述注明 `Closes #编号`、改动与自测方式；模块负责人见 `CODEOWNERS`。
4. 不提交 `data/raw/`、`data/processed/`、虚拟环境、`__pycache__` 与大体积中间文件；仅保留 `data/sample/` 小样本与生成脚本。
