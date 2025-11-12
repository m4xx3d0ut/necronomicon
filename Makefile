PY?=python3
VENV?=.venv
PIP=$(VENV)/bin/pip
PYTHON=$(VENV)/bin/python
UVICORN=$(VENV)/bin/uvicorn
PYTEST=$(VENV)/bin/pytest
PRECOMMIT=$(VENV)/bin/pre-commit

.PHONY: setup dev dev-codex test fmt lint hooks build clean

setup:
	$(PY) -m venv $(VENV)
	$(PIP) install -U pip
	$(PIP) install -e .[dev]
	$(PRECOMMIT) install

dev:
	$(UVICORN) server.app:app --reload --port 8000

dev-codex:
	cd codex-adapter && npm install && npm run dev

test:
	$(PYTEST) -q --cov=server --cov-report=term-missing

fmt:
	$(VENV)/bin/black .

lint:
	$(VENV)/bin/ruff check .

hooks:
	$(PRECOMMIT) run --all-files

build:
	@echo "Build steps TBD (Docker/compose)"

clean:
	rm -rf $(VENV) .pytest_cache .ruff_cache htmlcov coverage.xml

compose-up:
	cd infra && docker compose up --build

compose-down:
	cd infra && docker compose down
