# 数据契约与字段说明（v1.0，2026-12-22 冻结）

本文件由组长（A）维护，是 `data/processed/` 与 `data/sample/` 中所有 CSV 的字段口径依据。下游 B、C、D、E 的脚本均按本文件读取字段；如需变更字段，先在群内同步并更新本文件版本号。

## 1. 通用约定

- 编码：UTF-8（无 BOM），逗号分隔，首行为字段名。
- 时间：`author_date` 统一为 UTC 的 ISO 8601 字符串，例：`2026-11-30T12:34:56+00:00`；`release_date` 为 UTC 日期 `YYYY-MM-DD`。
- 截止日：`data_cutoff=2026-11-30`（含当天）；若 `config/repos.yaml` 的 `start_date` 非空，则只保留该日期及之后的记录。
- 布尔值：统一写为 `True` / `False`。
- 生成目录：原始克隆 `data/raw/<repo>/`、原始提取 `data/raw/extracted/`、清洗结果 `data/processed/`、联调样本 `data/sample/`。`data/raw/` 与 `data/processed/` 不入库，`data/sample/` 入库。

## 2. commits.csv

一行 = 一条提交（合并提交保留，并用 `is_merge` 标记）。

| 字段 | 类型 | 说明 |
|---|---|---|
| repo | str | 仓库名，当前固定为 `flask` |
| commit_hash | str | 40 位小写 Git commit SHA |
| author_name | str | 提交作者原始显示名 |
| author_email | str | 提交作者原始邮箱（统一小写） |
| author_id | str | 归一化后的作者 ID，形如 `au_xxxxxxxxxx`，与 `authors.csv` 对应 |
| author_date | str | 作者提交时间（UTC，ISO 8601） |
| commit_type | str | 提交类型，A 阶段留空，由 B 的 `classify.py` 回填（feat/fix/docs/test/refactor/chore/ci/other） |
| lines_added | int | 该提交新增行数（来自 Git numstat） |
| lines_deleted | int | 该提交删除行数（来自 Git numstat） |
| files_changed | int | 该提交涉及的文件数 |
| is_merge | bool | 是否为合并提交（父提交数 > 1） |

口径说明：

- `author_date` 取 Git 的 author date（不是 committer date），统一换算为 UTC。
- 合并提交的 `lines_added` / `lines_deleted` / `files_changed` 为 Git 相对第一父提交的统计；若 Git 未返回统计则为 0（Analyst 可在统计常规提交时按 `is_merge` 过滤）。
- `commit_type` 为空表示尚未分类，不是缺失错误。

## 3. file_changes.csv

一行 = 一条提交中一个文件的改动。

| 字段 | 类型 | 说明 |
|---|---|---|
| repo | str | 仓库名 |
| commit_hash | str | 对应提交 SHA，必能在 `commits.csv` 中找到 |
| file_path | str | 仓库内相对路径（使用 `/`） |
| change_type | str | 单字母：`A` 新增、`M` 修改、`D` 删除、`T` 类型变更。当前关闭重命名检测，重命名会拆成 `D` + `A` 两条记录 |
| lines_added | int | 该文件新增行数 |
| lines_deleted | int | 该文件删除行数 |
| is_test_file | bool | 是否为测试文件：路径含 `tests/`、`testing/`，或文件名以 `test_` 开头、`_test.py` 结尾、或 `conftest.py` |
| is_doc_file | bool | 是否为文档文件：位于 `docs/`、`doc/`，或后缀为 `.md/.rst/.txt/.adoc`，或文件名以 `readme/changelog/changes` 开头 |

## 4. releases.csv

一行 = 一个版本 tag。

| 字段 | 类型 | 说明 |
|---|---|---|
| repo | str | 仓库名 |
| tag | str | Git tag 名称（如 `3.1.0`） |
| release_date | str | 发布日期 `YYYY-MM-DD`（UTC）：附注 tag 取 tagger 日期，轻量 tag 取所指向提交的提交日期 |
| commit_hash | str | tag 指向的 commit SHA |

## 5. authors.csv

一行 = 一个归一化作者。

| 字段 | 类型 | 说明 |
|---|---|---|
| author_id | str | 作者 ID，`au_` + 规范姓名（忽略大小写）SHA-1 前 10 位，重复生成保持稳定 |
| canonical_name | str | 规范姓名：优先取 `config/authors_aliases.csv` 中的映射，否则取该邮箱出现次数最多的显示名 |
| emails | str | 该作者名下所有邮箱（小写），多个邮箱用英文分号 `;` 分隔 |

归一化规则：

1. 邮箱统一转小写并按邮箱统计其最常见的 `author_name`。
2. 若邮箱在 `config/authors_aliases.csv` 中有映射，则以映射的 `canonical_name` 为准。
3. 不同邮箱的 `canonical_name` 忽略大小写后相同则合并为同一作者。
4. 机器人账号不单独剔除，仍按同样规则保留在 `authors.csv` 与 `commits.csv` 中；如需排除，由分析脚本依据 `config/bots.yaml` 的规则过滤，避免污染原始统计口径。

## 6. data/sample/

- 由 `python src/collect/make_sample.py` 生成，固定随机种子 `42`。
- 默认抽取 300 条提交，配套抽取对应的 `file_changes` 与 `authors`；`releases` 全量保留（数量少于 200 条，不抽样），规则见 `data/sample/README.md`。
- `data/sample/` 的字段与 `data/processed/` 完全一致，B、C、D、E 可先用样本开发，全量数据到位后无需改字段直接切换目录。

## 7. 一键复现

```bash
# 首次或需要更新 Flask 仓库时
python src/collect/run_collect.py

# 已克隆过、只需重新提取与清洗
python src/collect/run_collect.py --skip-clone

# 也可分步执行
python src/collect/clone_repos.py --config config/repos.yaml
python src/collect/extract_commits.py --config config/repos.yaml
python src/collect/clean.py --config config/repos.yaml
python src/collect/make_sample.py --n-commits 300 --seed 42
```

## 8. 变更记录

| 版本 | 日期 | 说明 |
|---|---|---|
| v1.0 | 2026-12-22 | 初版冻结：commits、file_changes、releases、authors 四表字段与口径 |