# Flask 提交历史图件

在仓库根目录安装 `requirements.txt` 中的依赖后运行：

```powershell
python -m src.viz.make_all
```

默认使用 `data/sample/`。命令在 `report/figures/` 写入 300 dpi 的 PNG 和文字转为路径的 SVG，并在 `report/tables/` 写入汇总 CSV。可用 `--figures-dir`、`--tables-dir` 指定输出位置。脚本自动选用系统中的中文字体，亦可用 `--font` 指定字体文件。

| 编号 | 图文件 | 内容 |
| --- | --- | --- |
| 1 | `fig1_monthly_commits` | 月度提交数与增删行数，标注主要版本发布日期 |
| 2 | `fig2_type_share` | 各提交类型在当月的占比，空类型计入“未分类” |
| 3 | `fig3_contributor_concentration` | Top 1、Top 5 提交占比与达到 50%、80% 覆盖率的最少作者数 |
| 4 | `fig4_release_cadence` | 相邻标签的日期间隔与发布窗口内提交次数 |
| 5 | `fig5_contributor_distribution` | 全体作者提交量长尾与前十名 |
| 6 | `fig6_contributor_retention` | 按首次观测提交年份分组的 12 个月留存率 |

## 样本口径与抽查

当前图件基于 A 提供的 300 条随机样本提交和全量标签。样本包含采集阶段保留的合并提交和机器人账号。留存率仅计入截至 `config/repos.yaml` 的 `data_cutoff` 可完整观察 12 个月的作者。发布窗口以 UTC 日期计算，前一个标签日期不计入，当前标签日期计入。

- 2024 年 4 月有 2 条样本提交，新增 7 行，Top 1 的提交占比为 50%。
- 2024 年 4 月两条样本提交的 `commit_type` 均为空，未分类占比为 100%。
- 样本中 3.1.0 与前一个标签相隔 20 天，该发布窗口内有 2 条样本提交。

`--data-dir` 可切换到另一套符合 `docs/data_dictionary.md` 的 `commits.csv`、`authors.csv` 和 `releases.csv`。正式报告图件需要接入 B、C 的指标 CSV 后重绘并对账。当前契约仍只有源表字段，图件使用源表生成上述样本统计。
