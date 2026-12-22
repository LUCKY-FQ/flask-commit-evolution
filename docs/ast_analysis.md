# B 模块 · 历史源码分析与分类评价

对应 [#13](https://github.com/LUCKY-FQ/flask-commit-evolution/issues/13) 和 [#14](https://github.com/LUCKY-FQ/flask-commit-evolution/issues/14)。[原分类流程](commit_trends.md)和 D 使用的 CSV 保持不变。扩展实验需要完整的本地 Flask Git 历史，不增加 Python 依赖。

新增的[提交意图分类与独立盲评](intent.md)在以下四种方法基础上比较 M5，单独记录 AI 盲标与人工复核。

## 复现

在项目根目录激活虚拟环境。数据采集使用 A 的脚本。已有完整的 `data/raw/flask` 时跳过克隆。

```powershell
python src/collect/clone_repos.py
python -m src.analyze.run_evolution
python -m pytest -q
```

默认读取 `data/sample`，结果在 `data/processed/evolution`。以下命令在独立目录重做全量实验，不覆盖已跟踪的样本或首版报告表。

```powershell
$source = 'data/processed/check-full'
$out = 'data/processed/evolution-full'
python src/collect/run_collect.py --skip-clone --out-dir $source --sample-dir data/processed/check-sample
python -m src.analyze.run_evolution --data-dir $source --output-dir $out
python -m src.analyze.study $out --data-dir $source
python -m src.analyze.review $out
```

本次上游快照为 [49943b5](https://github.com/pallets/flask/commit/49943b5a94413a530761350f04e896f76e8d620e)，截止日为 2026-11-30。若上游 main 继续变动，可在单独的本地克隆中将 main 定位到这个提交再运行 A 的采集脚本。仅按作者时间截止可能纳入后续合并的旧提交。比较前请核对 5,566 条提交和 17,645 条文件记录。

再次调分类规则时，给 `run_evolution` 加 `--reuse-ast`。输入 CSV、配置、解析代码、Python 版本或三份缓存表变化时会拒绝复用。重新生成 AST 请去掉该参数。报告表默认在输出目录下的 `tables/`，确定数据范围后可给 `study` 增加 `--tables-dir report/tables`。所有实验目录只放生成物，标注文件请另存。

## 结果索引

| 文件 | 复核用途 |
|---|---|
| `structure.csv` | 按 SHA 记录 Python 文件数、解析状态、各类函数事件、基类变化及重复定义消歧数 |
| `events.csv` | 事件类别、变更前后路径、限定名、定义行号、签名是否变化、相似度与整文件消歧标记 |
| `diagnostics.csv` | 需适配或未能解析的每个文件版本，含方向、Git 对象 ID、处理行号和错误 |
| `ast_manifest.json` | 复用校验值、对象引用数、独立对象数、峰值缓存量和解析状态汇总 |
| `predictions.csv` | 同一 SHA 的四种预测、文件规则与 AST 规则，含合并标志 |
| `coverage.csv` | 非合并提交中得到具体类别的比例，以及相对基线的改判条数 |
| `commits_typed.csv`、`metrics/` | 实验版本的分类和月季表，独立保存，字段与首版一致 |
| `review50.*`、`holdout150.*` | 人工复核清单及离线页面。仅在对应抽样总体足够时生成 |

## 匹配规则和解释边界

1. Git 批量给出提交和第一父版本的原始对象 ID，根提交与空树比较。禁用重命名检测，与 A 的路径逐项核对。按对象 ID 复用不可变的解析结果，最后一次使用后释放。只读源码，不执行历史模块。
2. 在 Python 原生解析失败时，仅对报错位置的旧式 except、print、raise 做有限的单行转换。记录位置和 `legacy` 状态。遇到无法解析的文件，整次提交标为 `failed` 并跳过配对。此时事件列的 0 不能解释为没有变更。无 Python 文件单列为 `no_python`。
3. 提取模块和类中直接声明的函数、异步函数、方法及嵌套类。内部函数算作外层实现的一部分，不递归展开条件分支内的定义。区分语法签名、装饰器、方法体和文档字符串。签名变化可与修改或迁移重叠。基类变化只比较同路径同限定名类的显式基类列表。
4. 同位置先抵消相同声明，再按限定名和签名配对，最后按唯一位置配对。其余定义只有在名称、签名、方法体和文档均相同且双方唯一时记为严格迁移。相同定义有多个候选时，允许以唯一的整文件同内容迁移和行号消歧。仍有冲突时保留 `ambiguous_old/new`。
5. 名称改变而签名与方法体完全相同的唯一非平凡定义记为 `rename_candidate`。其余同名且两侧唯一的定义，将各语句的 AST 广度优先节点序列拼接，保留标识符、属性名和常量，构建连续四元组集合。两侧各至少四个不同片段时，计算 Dice 相似度 2|A∩B|/(|A|+|B|)，达到 0.80 记为 `move_candidate`。两类候选均单列。相似度为 1 也不能证明签名、文档或运行行为相同。
6. 严格迁移按定义节点计数。同一提交内每个节点至多消费一次。剩余单侧定义记作新增和删除，因此复杂重写可能被拆成一次删除和一次新增。没有跟踪跨多次提交的逐步迁移。

## 分类与人工复核

标题模型只匹配标题，基线沿用首版的单一文件用途优先规则。文件增强模型对基线未决项计算各类路径的变更行权重，每文件至少一票。结合标题提示、支持性文件组合和 80% 的主导权重等规则判断。AST 模型进一步识别仅改文档、结构迁移和新增定义等证据，具体优先级见 [enhance.py](../src/analyze/enhance.py)。合并统一 other，既有趋势表含合并，分类覆盖率与人工实验均排除合并。

打开输出目录内的 `review50.html`。先读标题和补丁，用 1–8 选主要意图，方向键切换，可填写理由。浏览器允许本地存储时会自动保存进度，请及时导出 CSV。页面不含预测。也可直接在清单副本填写 `review_type`。

| 标签 | 人工判断依据 |
|---|---|
| feat / fix | 新增可用能力 / 纠正错误行为。先看源码及测试期望，避免把 “add test” 当新增能力 |
| docs / test | 说明、注释、文档字符串 / 仅测试、夹具、测试用例维护 |
| refactor | 有重组、替换或移动证据，主要目标是改变实现组织 |
| chore / ci | 发布、依赖、格式、打包 / 持续集成及自动化任务 |
| other | 不足以可靠确定目的，或多重意图没有主次。无法判断时在备注中说明 |

开发集按固定种子 42 抽取首版的 50 个非合并提交，用于查错。评价集从全量中排除原样本非合并 SHA 及同标题记录，再从排序后的剩余 SHA 用种子 2026 抽取 150 条。两批不混算。评价前固定规则和人工口径，之后如按评价结果继续调参，应另取新的验证样本。导出后按实际下载路径执行下列命令。

```powershell
python -m src.analyze.evaluate $out review50 "$HOME/Downloads/review50-labels.csv"
python -m src.analyze.evaluate $out holdout150 "$HOME/Downloads/holdout150-labels.csv"
```

必须对每个 SHA 恰好给出一个合法标签。评价结果在同名子目录下，包括正确率、逐类精确率/召回率/F1、混淆矩阵、逐条对照及相对基线的纠对和改错数量。Macro-F1 固定对八类取平均，分母为零时该类记 0，请同时报告各类样本数。没有人工标注时仅报告覆盖率与改判数量。
