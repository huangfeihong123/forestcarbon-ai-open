# ForestCarbon.AI 开发快捷命令（在已激活的 conda 环境 forestcarbon 中使用）
.PHONY: help env install test run clean

help:
	@echo "make env              # 创建 conda 环境 (conda env create -f environment.yml)"
	@echo "make install          # 可编辑安装后端包 (pip install -e ./backend)"
	@echo "make test             # 运行全部测试"
	@echo "make run              # 启动 FastAPI (uvicorn)"

env:
	conda env create -f environment.yml

install:
	pip install -e ./backend

test:
	cd backend && PYTHONPATH=. pytest -q tests

run:
	cd backend && uvicorn app.main:app --reload

clean:
	find . -type d -name __pycache__ -prune -exec rm -rf {} +
