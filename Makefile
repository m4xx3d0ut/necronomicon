PY?=python3
VENV?=.venv
PIP=$(VENV)/bin/pip
PYTHON=$(VENV)/bin/python
UVICORN=$(VENV)/bin/uvicorn
PYTEST=$(VENV)/bin/pytest
PRECOMMIT=$(VENV)/bin/pre-commit
BACKEND_PORT?=8800

.PHONY: setup dev dev-backend dev-backend-noreload dev-codex test fmt lint hooks build clean kill reset-db

setup:
	$(PY) -m venv $(VENV)
	$(PIP) install -U pip
	$(PIP) install -e .[dev]
	$(PRECOMMIT) install

dev:
	# Run backend and codex-adapter concurrently with robust signal handling.
	# Ctrl+C stops both processes cleanly.
	BACKEND_PORT=$(BACKEND_PORT) exec bash tools/dev.sh

dev-backend:
	# Backend only; exec so SIGINT is delivered directly to uvicorn
	exec $(UVICORN) server.app:app --reload --port $(BACKEND_PORT)

dev-backend-noreload:
	# Backend only, no autoreload (more stable for testing)
	exec $(UVICORN) server.app:app --port $(BACKEND_PORT)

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

kill:
	# Force-stop lingering dev services (uvicorn + codex adapter)
	BACKEND_PORT=$(BACKEND_PORT) bash tools/kill_dev.sh

reset-db:
	rm -f var/data.db
	rm -f agents/transcripts/*.jsonl
	@echo "Database and transcripts cleared. Restart the app to re-seed the default PM agent."

compose-up:
	cd infra && docker compose up --build

compose-down:
	cd infra && docker compose down
