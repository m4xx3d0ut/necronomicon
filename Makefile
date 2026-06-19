PY?=python3
VENV?=.venv
PIP=$(VENV)/bin/pip
PYTHON=$(VENV)/bin/python
UVICORN=$(VENV)/bin/uvicorn
PYTEST=$(VENV)/bin/pytest
PRECOMMIT=$(VENV)/bin/pre-commit
BACKEND_PORT?=8800
BACKEND_HOST?=0.0.0.0

.PHONY: setup dev dev-backend dev-backend-noreload dev-codex codex-ada test fmt lint smoke-codex smoke-codex-local hooks build wheelhouse clean kill reset-db
.PHONY: smoke-codex-mcp
.PHONY: smoke-codex-local-done
.PHONY: mcp-task-registry mcp-task-registry-health mcp-task-registry-supervise
.PHONY: task-log smoke-tasks
.PHONY: compose-dev-up compose-dev-down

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

mcp-task-registry:
	# MCP stdio server for task registry tools (expects backend on :8800 by default)
	bash -lc 'set -a; source .env 2>/dev/null || true; set +a; exec "$(PYTHON)" tools/task_registry_mcp_server.py'

mcp-task-registry-health:
	bash -lc 'set -a; source .env 2>/dev/null || true; set +a; exec "$(PYTHON)" tools/task_registry_mcp_server.py --health'

mcp-task-registry-supervise:
	# Keep MCP stdio server alive with auto-restart/backoff
	bash -lc 'set -a; source .env 2>/dev/null || true; set +a; exec "$(PYTHON)" tools/task_registry_mcp_supervisor.py'

dev-codex:
	set -a; \
	. .env 2>/dev/null || true; \
	set +a; \
	cd codex-adapter && npm install && npm run dev

codex-ada:
	bash tools/run_adapter.sh

# codex-ada-local is temporarily disabled because sourcing .env changes
# Codex model/flags in a way that can require API auth and cause 401s.
# Start the local adapter directly with Python instead:
#   $ python tools/codex_local_adapter.py
# If you really want a make target, run:
#   $ CODEX_FLAGS= CODEX_DEFAULT_MODEL= make -e codex-ada-local-direct

.PHONY: codex-ada-local-direct
codex-ada-local-direct:
	REPO_ROOT="$(CURDIR)" "$(PYTHON)" tools/codex_local_adapter.py

TESTARGS?=
TASKARGS?=

test:
	$(PYTEST) -q --cov=server --cov-report=term-missing $(TESTARGS)

fmt:
	$(VENV)/bin/black .

lint:
	$(VENV)/bin/ruff check .

smoke-codex:
	CODEX_URL=$${CODEX_ADAPTER_URL:-http://localhost:8787}; \
	WORKSPACE=$${CODEX_SMOKE_WORKSPACE:-local_pm_workdirs/default}; \
	MESSAGE=$${CODEX_SMOKE_MESSAGE:-status}; \
	$(PYTHON) tools/codex_adapter_bench.py --url "$$CODEX_URL" --workspace "$$WORKSPACE" --message "$$MESSAGE"

smoke-codex-local:
	CODEX_LOCAL_URL=$${CODEX_LOCAL_URL:-http://localhost:8790}; \
	MESSAGE=$${CODEX_SMOKE_MESSAGE:-status}; \
	WORKSPACE=$${CODEX_SMOKE_WORKSPACE:-.}; \
	MODE=$${CODEX_SMOKE_MODE:-mcp-health}; \
	BACKEND_URL=$${CODEX_SMOKE_BACKEND_URL:-http://localhost:8800}; \
	$(PYTHON) tools/smoke_codex_local.py --mode "$$MODE" --backend-url "$$BACKEND_URL" --url "$$CODEX_LOCAL_URL" --workspace "$$WORKSPACE" --message "$$MESSAGE"

smoke-codex-local-done:
	@echo "Starting codex-local done-token smoke (adapter must be running on :8790)"; \
	$(PYTHON) tools/smoke_codex_local_done.py

smoke-codex-mcp:
	FEATURE_CODEX_MCP=1 $(PYTHON) tools/codex_mcp_smoke.py --message "$${CODEX_MCP_SMOKE_MESSAGE:-test test test, short response please}" --room "$${CODEX_MCP_SMOKE_ROOM:-mcp_smoke}" --cwd "$${CODEX_MCP_SMOKE_CWD:-}"

task-log:
	TASK_REGISTRY_DB_PATH=$${TASK_REGISTRY_DB_PATH:-var/task_registry.db} $(PYTHON) tools/print_task_history.py $(TASKARGS)

smoke-tasks:
	TASK_REGISTRY_DB_PATH=$${TASK_REGISTRY_DB_PATH:-var/task_registry.db} $(PYTHON) tools/smoke_tasks.py

hooks:
	$(PRECOMMIT) run --all-files

build: wheelhouse

wheelhouse:
	scripts/build_wheelhouse.sh --out dist/necronomicon-wheelhouse --python "$(PY)"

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
		if [ -d "$$target" ]; then \
			find "$$target" -mindepth 1 -maxdepth 1 -type d -exec rm -rf {} +; \
			echo "PM workdir subfolders cleared ($$target)"; \
		else \
			echo "PM workdir path not found ($$target)"; \
		fi; \
	else \
		echo "PM workdirs preserved (PM_WORKDIRS_PRUNE_ON_RESET=0)"; \
	fi

reset-task-registry:
	rm -f var/task_registry.db
	rm -f var/logs/pm.jsonl var/logs/dev.jsonl var/logs/task_registry_mcp.log
	@echo "Task registry DB and MCP logs cleared"

reset-db-all: reset-db reset-task-registry
	@echo "Database and transcripts cleared. Restart the app to re-seed the default PM agent."

compose-up:
	cd infra && docker compose up --build

compose-down:
	cd infra && docker compose down

compose-dev-up:
	cd infra && docker compose -f docker-compose.dev.yml up --build

compose-dev-down:
	cd infra && docker compose -f docker-compose.dev.yml down -v
