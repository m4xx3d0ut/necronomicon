#!/usr/bin/env bash
set -Eeuo pipefail

# Dev orchestrator: run backend (uvicorn --reload) and codex-adapter concurrently.
# Cleanly forwards Ctrl+C (SIGINT) and tears down both on exit.

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")"/.. && pwd)"
cd "$ROOT_DIR"

if [[ -f .env ]]; then
  set -a
  # shellcheck disable=SC1091
  source .env
  set +a
fi

PM_BASE="${PM_WORKDIRS:-local_pm_workdirs}"
if [[ -z "$PM_BASE" ]]; then
  PM_BASE="local_pm_workdirs"
fi
if [[ "$PM_BASE" == /* ]]; then
  PM_ROOT_RAW="$PM_BASE"
else
  PM_ROOT_RAW="$ROOT_DIR/$PM_BASE"
fi
PM_ROOT="$(python3 -c 'import os,sys; path=sys.argv[1]; os.makedirs(path, exist_ok=True); print(os.path.abspath(path))' "$PM_ROOT_RAW")"
if [[ -z "${CODEX_HOME:-}" ]]; then
  export CODEX_HOME="$PM_ROOT"
fi

VENV=".venv"
UVICORN="$VENV/bin/uvicorn"
BACKEND_PORT="${BACKEND_PORT:-8800}"
BACKEND_HOST="${BACKEND_HOST:-0.0.0.0}"

if [[ ! -x "$UVICORN" ]]; then
  echo "[dev] Missing $UVICORN. Run 'make setup' first." >&2
  exit 1
fi

cleanup() {
  # Send TERM to entire process group; ignore errors if already dead
  trap - INT TERM EXIT
  kill 0 2>/dev/null || true
}

trap cleanup INT TERM EXIT

echo "[dev] starting backend: uvicorn server.app:app --reload --host ${BACKEND_HOST} --port ${BACKEND_PORT}"
"$UVICORN" server.app:app --reload --host "${BACKEND_HOST}" --port "${BACKEND_PORT}" &
BACK_PID=$!

echo "[dev] starting codex-adapter: npm run dev"
(
  cd codex-adapter
  # install deps if node_modules missing; keep output tidy
  if [[ ! -d node_modules ]]; then
    npm install --no-fund --no-audit --silent
  fi
  REPO_ROOT="$ROOT_DIR" npm run dev
) &
ADAPT_PID=$!

# Wait for the first one to exit, then clean up the rest via trap
set +e
wait -n "$BACK_PID" "$ADAPT_PID"
status=$?

# Trigger cleanup and wait for others
cleanup
wait || true

exit $status
