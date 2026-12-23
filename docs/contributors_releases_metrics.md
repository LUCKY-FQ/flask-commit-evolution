# 贡献者结构与发布节奏指标（C 模块）

本文件定义 `src/analyze/contributors.py` 与 `src/analyze/releases.py` 的输入、过滤规则、字段口径与复现命令，供 D（可视化）、E（测试）及 A（报告统稿）对齐使用。源表字段仍以 `docs/data_dictionary.md`（v1.0，2026-12-22 冻结）为准。

## 1. 输入与过滤规则

输入目录默认为 `data/processed/`，包含数据契约中的 `commits.csv`、`authors.csv`、`releases.csv`。样本联调时传入 `--data-dir data/sample`。

默认过滤（按顺序执行，并在日志中打印每一步剔除数）：

1. **时间窗口**：按 `config/repos.yaml` 的 `data_cutoff`（含当天）与 `start_date`（非空时含当天）过滤 `author_date` / `release_date`。超出截止日的版本 tag 会记录日志并从 `release_metrics.csv` 排除。
2. **合并提交**：遵循 `config/bots.yaml` 的 `exclude_merge_commits: true`，不把 `is_merge=True` 的提交计入常规统计。
3. **机器人账号**：依据 `config/bots.yaml` 的 `bot_patterns` 与 `bot_keywords`（对 `author_name`、`author_email` 做不区分大小写的包含匹配），默认不计入贡献者与发布窗口指标。

可用 `--include-merges`、`--include-bots` 分别恢复合并提交与机器人提交的原始口径；两者都不加时即默认分析口径。

其他一致性要求：

- 参与统计的每条提交，其 `author_id` 必须能在 `authors.csv` 中找到，否则脚本报错并给出示例（无孤儿）。
- 输出中只出现参与统计后有提交的作者；`authors.csv` 中仅有合并或机器人提交的作者不会出现在 `contributors*.csv` 中。
- 数值列按整数输出，占比/速率列保留 6 位小数并四舍五入；缺失值写空字符串，布尔值写 `True` / `False`。
- 所有结果文件都由脚本重新生成，`data/processed/` 不提交到 Git（见 README 协作约定）。

## 2. 贡献者指标

### `contributors.csv`（全周期）

一行 = 一个在全周期内有有效提交的作者，按 `commits` 降序、`lines_added` 降序、`lines_deleted` 降序、`author_id` 升序排列。

| 字段 | 类型 | 说明 |
|---|---|---|
| author_id | str | 归一化作者 ID，对应 `authors.csv` |
| canonical_name | str | 作者规范姓名，取自 `authors.csv` |
| commits | int | 全周期有效提交数 |
| share | float | 该作者提交数 / 全周期有效提交总数，全体作者合计为 1（6 位小数舍入误差内） |
| lines_added | int | 有效提交的新增行数合计 |
| lines_deleted | int | 有效提交的删除行数合计 |
| first_commit | str | 全周期内最早提交时间，UTC ISO 8601（如 `2010-04-08T17:03:15+00:00`） |
| last_commit | str | 全周期内最晚提交时间，UTC ISO 8601 |
| is_core | bool | 是否核心贡献者，定义见下文 |

### `contributors_yearly.csv`（年度）

一行 = 一个年份内至少有一条有效提交的作者。字段为 `year` 加上 `contributors.csv` 的全部字段（`year` 在前）。

- `share`、`is_core`、`first_commit`、`last_commit` 都在该年度内计算；每年的 `share` 合计为 1（6 位小数舍入误差内）。
- 只输出有有效提交的年份与作者，不为无提交年份补空行。
- 排序：`year` 升序，随后同 `contributors.csv`。

### 核心贡献者与 bus factor 口径

- **核心贡献者 `is_core`**：把该周期内的作者按 `commits` 降序（并列时依次按 `lines_added` 降序、`lines_deleted` 降序、`author_id` 升序）排列，取累计提交数首次达到该周期总提交数 **80%** 所需的最少作者集合；集合内作者 `is_core=True`，其余为 `False`。该集合人数等于同周期的 `bus_factor_80`。
- **bus factor（默认口径）**：覆盖总提交一定比例所需的最少作者数。主口径为 **`bus_factor_50`**，即按提交数降序累计达到总提交数 **50%** 所需的最少作者数；同时给出 `bus_factor_80` 作为 80% 覆盖率的补充口径。
- 计算使用整数比较（50%：`累计 * 2 >= 总数`；80%：`累计 * 5 >= 总数 * 4`），避免浮点误差；`0` 提交时不产生年度行。
- 例：全周期样本 195 条有效提交、73 位作者，提交数最高的 2 位作者累计覆盖 50% 以上，因此 `bus_factor_50=2`；覆盖 80% 需要 34 位作者，故 `bus_factor_80=34`，同时 `contributors.csv` 中有 34 行 `is_core=True`。

### `bus_factor.csv`

一行 = 一个统计周期：`period` 为 `all`（全周期）或四位年份（年度），`all` 行在前，其后年份升序。

| 字段 | 类型 | 说明 |
|---|---|---|
| period | str | `all` 或 `YYYY` |
| commits | int | 该周期有效提交总数 |
| authors | int | 该周期有有效提交的作者数（去重 `author_id`） |
| top1_share | float | 提交数最高 1 位作者的提交占比；作者不足 1 位时取全部作者 |
| top5_share | float | 提交数最高 5 位作者的提交占比；作者不足 5 位时取全部作者 |
| top10_share | float | 提交数最高 10 位作者的提交占比；作者不足 10 位时取全部作者 |
| bus_factor_50 | int | 覆盖 50% 提交所需的最少作者数（默认 bus factor 口径） |
| bus_factor_80 | int | 覆盖 80% 提交所需的最少作者数 |

## 3. 发布节奏指标

### `release_metrics.csv`

一行 = 一个 `releases.csv` 中的版本 tag（先按 `repo` 分组，组内按 `release_date` 升序、同日期按 `tag` 升序；输入顺序不一致会排序并记入异常明细，不会静默改动）。

窗口统一按 UTC 日期 **左开右闭** 定义：

- 本版本窗口：`(前一版本 release_date, 本版本 release_date]`；
- 下一版本窗口：`(本版本 release_date, 下一版本 release_date]`。

首个版本没有前置窗口，`interval_days`、`commits`、`authors`、`lines_added`、`lines_deleted`、`commits_per_day_before` 留空；最后一个版本没有下一窗口，`next_interval_days`、`next_commits`、`commits_per_day_after` 留空。同行日期导致窗口间隔为 0 天时，提交计数可为 0，但日均速率留空，不除以 0。

| 字段 | 类型 | 说明 |
|---|---|---|
| repo | str | 仓库名，当前为 `flask` |
| tag | str | 版本 tag |
| release_date | str | 发布日期 `YYYY-MM-DD`（UTC） |
| commit_hash | str | tag 指向的 commit SHA |
| interval_days | int | 距前一版本的日期间隔；首个版本为空 |
| commits | int | 本版本窗口内参与统计的提交数；首个版本为空 |
| authors | int | 本版本窗口内去重 `author_id` 数；首个版本为空 |
| lines_added | int | 本版本窗口内新增行数合计；首个版本为空 |
| lines_deleted | int | 本版本窗口内删除行数合计；首个版本为空 |
| commits_per_day_before | float | 发布前窗口日均提交速率 = `commits / interval_days`；首个版本或间隔为 0 时为空 |
| next_interval_days | int | 距下一版本的日期间隔；最后一个版本为空 |
| next_commits | int | 下一版本窗口内参与统计的提交数；最后一个版本为空 |
| commits_per_day_after | float | 发布后窗口日均提交速率 = `next_commits / next_interval_days`；最后一个版本或间隔为 0 时为空 |
| quality_flags | str | 数据质量/异常标记，多个用 `;` 分隔；正常版本为空 |

`post-release` 速率使用下一版本窗口，因此每个版本同时给出“发布前（到该版本为止）的窗口速率”和“发布后（到下一版本为止）的窗口速率”，与 `interval_days`、`commits`、`next_commits` 可相互复算。

### `release_anomalies.csv`

一行 = 一个 tag 的一个异常标记（`flag`），字段为 `repo, tag, release_date, commit_hash, flag, detail`。所有被标记的版本仍保留在 `release_metrics.csv` 中（除无法放入时间轴的日期异常与重复 tag 中被保留的最后一条之外的记录），异常不会静默丢弃。

| flag | 触发规则 | 处理 |
|---|---|---|
| series_tag | tag 以 `.x` 结尾（如 `2.3.x`） | 视为维护分支系列标签，保留并标记 |
| prerelease_tag | tag 以 `rc` / `alpha` / `beta` / `dev` / `a` / `b` 加可选数字结尾（如 `2.0.0rc1`） | 视为预发布/候选版本，保留并标记 |
| same_day_release | 同一 repo 内有多个 tag 的 `release_date` 相同 | 全部保留并标记，明细列出同日 tag |
| long_interval | 本版本 `interval_days > 365` | 保留并标记，阈值常量 `LONG_INTERVAL_DAYS = 365` |
| version_order_decrease | 按数字前缀解析的版本序号小于前一个非系列 tag 的版本序号（如按日期排序时维护分支版本回退） | 保留并标记，不按版本号重排 |
| shared_commit_hash | 同一 repo 内有多个 tag 指向同一非空 `commit_hash` | 全部保留并标记 |
| missing_commit_hash | `commit_hash` 为空 | 保留并标记 |
| duplicate_tag | 同一 `(repo, tag)` 出现多行 | 保留最后一条参与指标；被忽略的较早记录写入异常明细 |
| missing_release_date | `release_date` 为空 | 写入异常明细，不进入 `release_metrics.csv` |
| invalid_release_date | `release_date` 不是合法 `YYYY-MM-DD` | 写入异常明细，不进入 `release_metrics.csv` |
| input_order_unsorted | 输入 tag 顺序与 `(release_date, tag)` 升序不一致 | 按 `(release_date, tag)` 排序后统计，并追加一条汇总异常明细 |

说明：`release_date` 超出 `config/repos.yaml` 的 `data_cutoff`（或早于 `start_date`）的版本按数据窗口排除，只在运行日志中记录数量，不属于 tag 异常；`version_order_decrease` 对 `.x` 系列标签不更新比较基准。

## 4. 复现命令

```bash
# 一条命令生成 C 模块全部指标（样本联调；输出到 data/processed/metrics/）
python src/analyze/run_contributors_releases.py --data-dir data/sample

# 也可分别执行
python src/analyze/contributors.py --data-dir data/sample
python src/analyze/releases.py --data-dir data/sample

# 也可按模块方式运行
python -m src.analyze.contributors --data-dir data/sample
python -m src.analyze.releases --data-dir data/sample

# 全量数据就绪后（默认读取 data/processed/，写出 data/processed/metrics/）
python src/analyze/run_contributors_releases.py

# 如需恢复合并提交/机器人提交的原始口径
python src/analyze/run_contributors_releases.py --include-merges --include-bots
```

输出目录可用 `--out-dir` 指定；配置路径可用 `--config`、`--bots-config` 指定。

## 5. 样本核对（data/sample，2026-12-22）

按默认过滤口径运行 `python src/analyze/run_contributors_releases.py --data-dir data/sample`：

- 提交过滤：原始 300 条；剔除 95 条合并提交后，再剔除 10 条机器人提交（原始机器人提交共 12 条，其中 2 条为合并提交）；参与统计 195 条。
- `contributors.csv`：73 位作者；`share` 合计 0.999986（6 位小数舍入误差）；`is_core=True` 共 34 位，与 `bus_factor_80=34` 一致。
- `bus_factor.csv` 的全周期行：`commits=195`、`authors=73`、`top1_share=0.312821`、`top5_share=0.630769`、`top10_share=0.676923`、`bus_factor_50=2`、`bus_factor_80=34`。
- `release_metrics.csv`：69 个 tag 全部保留且按 `release_date` 升序；`3.1.0` 距前一版本（`2.3.x`）`interval_days=20`，窗口 `commits=2`、`authors=1`、`lines_added=8`、`lines_deleted=6`、`commits_per_day_before=0.1`；下一窗口 `next_interval_days=181`、`next_commits=1`、`commits_per_day_after=0.005525`。
- `release_anomalies.csv` 共 36 行：`same_day_release=18`、`series_tag=7`、`version_order_decrease=4`、`long_interval=3`、`prerelease_tag=2`、`shared_commit_hash=2`；样本中无缺失/非法日期、重复 tag 或输入乱序。所有异常 tag 均保留在 `release_metrics.csv` 的 `quality_flags` 中。
- 用源表独立复算可验证：`release_metrics` 的窗口计数与按日期直接筛选的提交数一致；`contributors_yearly.csv` 中每年的 `share` 合计为 1（6 位小数误差内），且每年 `is_core=True` 人数等于该年 `bus_factor_80`。

全量数据交付后，用默认命令重跑并核对 `data/processed/metrics/` 下 5 个输出文件（`contributors.csv`、`contributors_yearly.csv`、`bus_factor.csv`、`release_metrics.csv`、`release_anomalies.csv`）。
