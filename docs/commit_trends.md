# B 模块　提交分类与时间趋势

## 复现

在项目根目录激活虚拟环境。输入遵循[数据契约 v1.0](data_dictionary.md)，两个源表均只读。

```powershell
# 首次准备提交标题，已有 data/raw/flask 的同学跳过
python src/collect/clone_repos.py

# 样本联调，一条命令生成分类、月度和季度指标以及报告表
python src/analyze/trends.py --data-dir data/sample

# A 完成全量采集后，从 data/processed 读取并重新生成
python src/analyze/trends.py
```

若只需要分类，运行 `python src/analyze/classify.py --data-dir data/sample`。
两个入口均支持 `--repo-dir` 指定已有的 Flask 仓库，`--output-dir` 指定输出根目录。
趋势入口另支持 `--config` 和 `--tables-dir`。默认会覆盖上一轮的同名结果，保留多批结果时需同时指定两个输出目录。

契约没有提交标题，脚本从本地 Git 日志一次提取标题，用完整 SHA 匹配，不访问网络。
没有本地仓库或部分 SHA 缺失时会打印缺失的非合并提交数，相关行只用路径规则。
此模式用于离线检查接口，不能复现带标题的分类结果。正式出表前应确认没有缺失提示。

## 分类规则

每条提交只取一个标签，按以下顺序首次命中即停止。详细词表见 [classify.py](../src/analyze/classify.py)。

1. 合并提交统一计入 `other`，用 `is_merge` 单独识别，避免将被合并分支的工作再归入某个开发类型。
2. 全部文件属于同一非源码类别时直接采用该类别。工作流与持续集成配置归 `ci`，依赖清单和打包配置归 `chore`，测试路径及历史 `testsuite/` 归 `test`，文档归 `docs`。路径特例优先于文件标记，例如 `requirements/dev.txt` 属于依赖清单。
3. 其余提交先识别 `fix(cli):` 等显式类型前缀，再按 ci → chore → docs → test → fix → refactor → feat 匹配标题。修复类词优先于功能类词，例如含有 “do not allow” 的标题不会因 “allow” 被判为新功能。
4. 证据不足时归 `other`。机器人和普通作者使用同样规则，均纳入总量。这里统计全部提交活动，与 C 默认剔除合并和机器人后的贡献者统计分母不同。

## 输出和统计口径

| 默认路径 | 内容 |
|---|---|
| `data/processed/commits_typed.csv` | 保持 commits.csv 列顺序，填入 commit_type |
| `data/processed/metrics/monthly_trends.csv` | month 为 UTC 月初日期，按月连续补零 |
| `data/processed/metrics/quarterly_trends.csv` | quarter 为自然季度，如 2026Q1，按季连续补零 |
| `data/processed/metrics/type_share.csv` | month 和八类占比，仅有提交的月份 |
| `data/processed/metrics/quarterly_type_share.csv` | quarter 和八类占比，仅有提交的季度 |
| `report/tables/table_commit_types.csv` | 每类一行，commit_type、commits、share |

按 UTC 的 author_date 分期。起点为配置起始日或首条提交，终点为截止日（含当天）或末条提交。
趋势表统计提交数 commits、原表增删行之和 lines_added 和 lines_deleted、合并数 merge_commits、去重 author_id 数 active_authors、合并比例 merge_share。增删行含合并提交相对第一父提交的统计，可能重复计算变更，不代表独立代码量。
季度直接从提交明细聚合，作者在季内去重。占比分母是该期提交数，保留六位小数。空期在趋势表中全部填 0，占比无定义，绘图时按趋势时间轴对齐、留白。

D 可以直接读取指标并传给现有的 `plot_monthly` 和 `plot_type_share`。原有的 `src.viz.make_all` 仍从源表绘制样本预览，不会自动读取分类结果。

```python
import pandas as pd

metrics = "data/processed/metrics/"
monthly = pd.read_csv(metrics + "monthly_trends.csv", parse_dates=["month"], index_col="month")
shares = pd.read_csv(metrics + "type_share.csv", parse_dates=["month"], index_col="month")
shares = shares.reindex(monthly.index)
```

## 样本联调与人工复核

本次样本共 300 条，合并 95 条，覆盖 200 个月、67 个季度。125 个月有样本，其他月份仅表示未抽到提交。
使用完整本地 Git 历史时，127 条 other 中有 32 条为非合并提交。不能把 other 的比例直接解释为分类器漏判率。

用 Python 的 `random.Random(42).sample(non_merges, 50)` 从样本原顺序的非合并记录中无放回抽取 50 条。首版分类与人工复核一致 40 条，样本内准确率 80%。开发中参考过这批记录，不能据此估计独立测试集表现。下表列出三条首版误判。

| 提交 | 规则输出 | 复核线索 |
|---|---|---|
| [055cdc2](https://github.com/pallets/flask/commit/055cdc2625c0cdf8cea87524f5c6bcf07f7e5005) | other | CLI 移除了手动传递程序名的逻辑，由 Click 推断，可考虑 refactor |
| [ee8417d](https://github.com/pallets/flask/commit/ee8417dac8364f02524edffddff92329f15b95af) | other | 多个文件只更新版权年份，标题只写年份，可考虑 chore |
| [84ad89f](https://github.com/pallets/flask/commit/84ad89ffa4390d3327b4d35983dbb4e84293b8e2) | other | 标题只描述日志默认行为，差异还增加了日志策略配置项，可考虑 feat |

查看[50 条原始判断与理由](../report/tables/table_human_review50.csv)及[五种方法的对照与误差分析](../report/commit_evolution.md#人工复核与独立评价)。
