PY?=python3
VENV?=.venv
PIP=$(VENV)/bin/pip
PYTHON=$(VENV)/bin/python
UVICORN=$(VENV)/bin/uvicorn
PYTEST=$(VENV)/bin/pytest
PRECOMMIT=$(VENV)/bin/pre-commit
BACKEND_PORT?=8800
BACKEND_HOST?=0.0.0.0

.PHONY: setup dev dev-backend dev-backend-noreload dev-codex codex-ada test fmt lint smoke-codex hooks build clean kill reset-db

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
	bash -lc 'set -a; source .env 2>/dev/null || true; set +a; exec "$(UVICORN)" server.app:app --reload --host "$(BACKEND_HOST)" --port "$(BACKEND_PORT)"'

dev-backend-noreload:
	# Backend only, no autoreload (more stable for testing)
	bash -lc 'set -a; source .env 2>/dev/null || true; set +a; exec "$(UVICORN)" server.app:app --host "$(BACKEND_HOST)" --port "$(BACKEND_PORT)"'

dev-codex:
	set -a; \
	. .env 2>/dev/null || true; \
	set +a; \
	cd codex-adapter && npm install && npm run dev

codex-ada:
	REPO_ROOT=$(PWD) bash -lc 'set -a; \
	  source .env 2>/dev/null || true; \
	  set +a; \
  if [ -z "$$NVM_DIR" ]; then export NVM_DIR="$$HOME/.nvm"; fi; \
  if [ -s "$$NVM_DIR/nvm.sh" ]; then . "$$NVM_DIR/nvm.sh"; fi; \
	  cd codex-adapter; \
	  if [ ! -d node_modules ]; then npm install --no-fund --no-audit --silent; fi; \
	  npm run dev'

test:
	$(PYTEST) -q --cov=server --cov-report=term-missing

fmt:
	$(VENV)/bin/black .

lint:
	$(VENV)/bin/ruff check .

smoke-codex:
	CODEX_URL=$${CODEX_ADAPTER_URL:-http://localhost:8787}; \
	WORKSPACE=$${CODEX_SMOKE_WORKSPACE:-local_pm_workdirs/default}; \
	MESSAGE=$${CODEX_SMOKE_MESSAGE:-status}; \
	$(PYTHON) tools/codex_adapter_bench.py --url "$$CODEX_URL" --workspace "$$WORKSPACE" --message "$$MESSAGE"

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
	@if [ "$${PM_WORKDIRS_PRUNE_ON_RESET:-1}" != "0" ]; then \
		target="$${PM_WORKDIRS:-local_pm_workdirs}"; \
		if [ -n "$$target" ]; then rm -rf "$$target"; fi; \
		echo "PM workdirs cleared ($$target)"; \
	else \
		echo "PM workdirs preserved (PM_WORKDIRS_PRUNE_ON_RESET=0)"; \
	fi
	@echo "Database and transcripts cleared. Restart the app to re-seed the default PM agent."

compose-up:
	cd infra && docker compose up --build

compose-down:
	cd infra && docker compose down
