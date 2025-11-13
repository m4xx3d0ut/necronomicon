#!/usr/bin/env bash
set -Euo pipefail

# Helper target for `make kill`. Attempts to terminate the local dev stack
# (uvicorn backend + codex-adapter) without disturbing unrelated processes.

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")"/.. && pwd)"
cd "$ROOT_DIR"

BACKEND_PORT="${BACKEND_PORT:-8800}"
USER_NAME="$(id -un)"
DRY_RUN="${KILL_DRY_RUN:-0}"

declare -a TARGET_PIDS=()

log() {
  echo "[kill] $*"
}

add_pid_if_owned() {
  local pid="$1"
  [[ -z "$pid" ]] && return
  if ! [[ "$pid" =~ ^[0-9]+$ ]]; then
    return
  fi
  local owner
  owner=$(ps -p "$pid" -o user= 2>/dev/null | awk '{print $1}') || return
  if [[ "$owner" == "$USER_NAME" ]]; then
    TARGET_PIDS+=("$pid")
  fi
}

collect_from_port() {
  if command -v lsof >/dev/null 2>&1; then
    while IFS= read -r pid; do
      add_pid_if_owned "$pid"
    done < <(lsof -ti tcp:"$BACKEND_PORT" 2>/dev/null || true)
  elif command -v fuser >/dev/null 2>&1; then
    while IFS= read -r pid; do
      add_pid_if_owned "$pid"
    done < <(fuser -n tcp "$BACKEND_PORT" 2>/dev/null | tr ' ' '\n' || true)
  else
    log "lsof/fuser not available; skipping port scan"
  fi
}

collect_process_matches() {
  local pattern="$1"
  while IFS= read -r pid; do
    add_pid_if_owned "$pid"
  done < <(ps -u "$USER_NAME" -o pid=,command= 2>/dev/null | awk -v pat="$pattern" 'index($0, pat) > 0 {print $1}' || true)
}

collect_from_port
collect_process_matches "server.app:app --reload"
collect_process_matches ".venv/bin/uvicorn"
collect_process_matches "python -m uvicorn"
collect_process_matches "codex-adapter npm run dev"
collect_process_matches "node --watch ./src/index.js"

if [[ ${#TARGET_PIDS[@]} -eq 0 ]]; then
  log "Nothing to terminate."
  exit 0
fi

# Deduplicate
declare -A seen=()
declare -a UNIQUE_PIDS=()
for pid in "${TARGET_PIDS[@]}"; do
  [[ -z "$pid" ]] && continue
  if [[ -z "${seen[$pid]:-}" ]]; then
    seen[$pid]=1
    UNIQUE_PIDS+=("$pid")
  fi
done

kill_pids() {
  local reason="$1"
  shift || true
  local pid
  for pid in "$@"; do
    if ! kill -0 "$pid" 2>/dev/null; then
      continue
    fi
    if [[ "$DRY_RUN" == "1" ]]; then
      log "DRY TERM $pid ($reason)"
    else
      log "TERM $pid ($reason)"
      kill "$pid" 2>/dev/null || true
    fi
  done

  sleep 0.5

  for pid in "$@"; do
    if ! kill -0 "$pid" 2>/dev/null; then
      continue
    fi
    if [[ "$DRY_RUN" == "1" ]]; then
      log "DRY KILL $pid ($reason)"
    else
      log "KILL $pid ($reason)"
      kill -9 "$pid" 2>/dev/null || true
    fi
  done
}

kill_pids "dev stack" "${UNIQUE_PIDS[@]}"

if [[ "$DRY_RUN" == "1" ]]; then
  log "Dry run complete."
else
  log "Done."
fi
