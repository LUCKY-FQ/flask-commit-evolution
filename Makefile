PYTHON ?= python

.DEFAULT_GOAL := help

.PHONY: help all sample test contributions fixture

help:
	@echo "make all           全量一键复现：采集 -> 清洗 -> B/C 指标 -> D 图件 -> 贡献附录"
	@echo "make sample        用 data/sample 快速跑通同一流程（输出在 data/processed/sample-run）"
	@echo "make test          运行 pytest（需先激活已安装 requirements.txt 的虚拟环境）"
	@echo "make contributions 只重生成 report/tables/contribution_appendix.csv"
	@echo "make fixture       只生成合成 Git 测试仓库到 data/processed/fixture_repo"

all:
	$(PYTHON) scripts/run_all.py

sample:
	$(PYTHON) scripts/run_all.py --data-dir data/sample

test:
	$(PYTHON) -m pytest -q

contributions:
	$(PYTHON) scripts/export_contributions.py

fixture:
	$(PYTHON) scripts/make_fixture_repo.py --dest data/processed/fixture_repo --force
