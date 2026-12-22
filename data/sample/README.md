# data/sample 说明

- 生成命令：`python src/collect/make_sample.py --n-commits 300 --seed 42`
- commits：在全部 5566 条提交中按固定随机种子抽取 300 条，并按时间升序输出。
- file_changes：仅保留样本提交对应的行。
- authors：仅保留样本提交涉及的作者。
- releases：全量保留（共 63 条；tag 总数天然少于 200，故不抽样）。
- 字段口径与 `docs/data_dictionary.md` 一致；`commit_type` 在样本中暂为空，由 B 的脚本回填。
