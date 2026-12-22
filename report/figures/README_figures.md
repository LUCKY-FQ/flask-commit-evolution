# Flask 提交历史图件

当前图件使用截至 2026-11-30 的 Flask 全量历史。先在仓库根目录安装依赖，再执行以下命令。中间指标写入忽略版本控制的 `data/processed/`。

```powershell
python src/collect/run_collect.py --sample-dir data/processed/sample_check
python -m src.analyze.trends --tables-dir data/processed/metrics
python -m src.analyze.run_contributors_releases
python -m src.viz.make_all
```

指标准备好后，只需执行最后一条命令即可从 `data/processed/metrics/` 重绘 6 张图的 300 dpi PNG、SVG 版本和 3 张 CSV 汇总表，写入 `report/figures/` 和 `report/tables/`。用 `--metrics-dir` 可指定另一批指标。

运行 `python -m src.viz.make_all --data-dir data/sample` 可将样本图表写入 `data/processed/preview/`。两个模式均可用 `--figures-dir`、`--tables-dir` 指定输出目录，并通过 `--font` 指定字体。

| 编号 | 图文件 | 内容 |
| --- | --- | --- |
| 1 | `fig1_monthly_commits` | 月度提交数与增删行数，标注主要版本发布日期 |
| 2 | `fig2_type_share` | 各提交类型在当月的占比，空类型计入“未分类” |
| 3 | `fig3_contributor_concentration` | Top 1、Top 5 提交占比与达到 50%、80% 覆盖率的最少作者数 |
| 4 | `fig4_release_cadence` | 相邻标签的日期间隔与发布窗口内提交次数 |
| 5 | `fig5_contributor_distribution` | 全体作者提交量长尾与前十名 |
| 6 | `fig6_contributor_retention` | 按首次观测提交年份分组的 12 个月留存率 |

## 正式指标口径与复核

图 1、2 使用 B 的全部 5,566 条提交，覆盖 200 个月，按 B 的八种类型展示。图 3 按 C 的年度 bus_factor.csv 展示集中度。图 4、5 分别取自 C 的 release_metrics.csv、contributors.csv。图 6 从源提交按 C 的过滤规则计算首次提交后 12 个月内再次提交的比例，只计入截至截止日可完整观测 12 个月的作者。

- 2024 年 4 月有 24 次提交，新增 1,560 行、删除 1,351 行。
- C 排除 1,734 条合并提交和余下的 150 条机器人提交，共 3,682 条有效提交、833 位作者。全周期覆盖 50% 和 80% 提交分别需要 3 人和 159 人。
- 3.1.0 对应窗口为 20 天，包含 19 条有效提交、2 位作者。窗口按 UTC 日期左开右闭。

年度汇总表沿用 B 的提交口径，头部作者表和版本窗口表沿用 C 的有效提交口径。
