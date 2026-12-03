.PHONY: install check

install:
	python -m pip install -r requirements-dev.txt

check:
	python -m ruff check .
	python -m ruff format --check .
	python -m mypy tests .github/scripts
	python -m pytest
	python .github/scripts/check_workflows.py
