# 开源项目提交历史演化分析——以 Flask 为例

《开源软件基础》课程大作业。以 GitHub 仓库 [pallets/flask](https://github.com/pallets/flask) 为唯一分析对象，基于其 Git 提交历史，统计并解释项目在提交活动、维护重心、贡献者结构与发布节奏等方面的演化特征。

- 数据截止日：2026-11-30
- 技术栈：Python 3.11+、PyDriller、GitPython、pandas、matplotlib、pytest、GitHub Actions

## 小组成员与分工

| 代号 | 姓名 | 学号 | GitHub 账号 | 负责模块 | 代码目录 |
|---|---|---|---|---|---|
| A（组长） | 【来思奇】 | 【20242081642】 | @【LUCKY-FQ】 | 数据采集与预处理、仓库整合 | `src/collect/`、`config/` |
| B | 【陈旭阳】 | 【20242081551】 | @【Madokamaes】 | 提交分类与时间趋势 | `src/analyze/classify.py`、`trends.py` |
| C | 【史家辉】 | 【20242081630】 | @【fulatin】 | 贡献者结构与发布节奏 | `src/analyze/contributors.py`、`releases.py` |
| D | 【吴昊沅】 | 【20242081305】 | @【chicm520】 | 可视化与图表生成 | `src/viz/`、`report/figures/` |
| E | 【赵昶欢】 | 【20242081270】 | @【zch-r】 | 测试、复现与统稿 | `tests/`、`scripts/`、`report/` |

## 仓库结构

```text
config/                 项目配置：仓库地址、时间窗口、bot 名单、作者别名
src/collect/            采集与预处理（A）
src/analyze/            提交分类、趋势指标、贡献者与发布指标（B、C）
src/viz/                图表与汇总表脚本（D）
tests/  scripts/        测试夹具与单元测试（E）
data/raw/               原始克隆（不入库）
data/processed/         处理后数据（脚本生成，不入库）
data/sample/            小样本（入库，供测试与演示）
report/                 报告源文件、figures/、tables/
.github/                Issue 模板与 CI 工作流
```

## 环境搭建

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

## 快速开始（复现）

> 由 E 在集成阶段补全一键命令（如 `make all`），在此之前请按各模块 README 或脚本说明执行。

```bash
# 示例（待 E 补全）
python src/collect/clone_repos.py --config config/repos.yaml
python src/collect/extract_commits.py --config config/repos.yaml
python src/analyze/classify.py
python src/viz/plot_trends.py
pytest -q
```

## 数据文件约定（12/22 冻结）

- `commits.csv`：repo、commit_hash、author_name、author_email、author_id、author_date、commit_type（由 B 回填）、lines_added、lines_deleted、files_changed、is_merge
- `file_changes.csv`：repo、commit_hash、file_path、change_type、lines_added、lines_deleted、is_test_file、is_doc_file
- `releases.csv`：repo、tag、release_date、commit_hash
- `authors.csv`：author_id、canonical_name、emails
- `metrics/*.csv`：monthly_trends、type_share、contributors、bus_factor、release_metrics

## 协作约定

1. `main` 分支受保护，禁止直接推送；每人从 `main` 切功能分支（`feat/collect`、`feat/classify`、`feat/contributors`、`feat/viz`、`test/e2e` 等），完成后发起 Pull Request，至少一人评审后合并。
2. 提交信息格式：`类型(模块): 说明`，如 `feat(collect): 增加机器人账号过滤`、`test(analyze): 补充分类器边界用例`、`docs(report): 完成贡献者结构章节初稿`。
3. 每人为自己模块建立 3–5 条 issue 并关联 milestone；PR 描述写 `Closes #编号`。
4. 不提交 `data/raw/`、`data/processed/`、虚拟环境与 `__pycache__`；结果文件必须能由脚本重新生成。
5. 模块负责人见 `CODEOWNERS`。
