#!/usr/bin/env bash
set -Eeuo pipefail

# Run only the codex-adapter in the foreground with clean signal handling.

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")"/.. && pwd)"
cd "$ROOT_DIR"

# Load .env if present
if [[ -f .env ]]; then
  set -a
  # shellcheck disable=SC1091
  source .env
  set +a
fi

# Ensure REPO_ROOT is the absolute project path for the adapter
export REPO_ROOT="$ROOT_DIR"

# Load NVM if available (mirror Makefile behavior)
if [[ -z "${NVM_DIR:-}" ]]; then export NVM_DIR="$HOME/.nvm"; fi
if [[ -s "$NVM_DIR/nvm.sh" ]]; then . "$NVM_DIR/nvm.sh"; fi

cleanup() {
  trap - INT TERM EXIT
  # Forward termination to child if still alive
  kill 0 2>/dev/null || true
}
trap cleanup INT TERM EXIT

cd codex-adapter

# Install deps once if missing
if [[ ! -d node_modules ]]; then
  npm install --no-fund --no-audit --silent
fi

# Replace shell with the node process so it stays attached to the TTY
exec -a codex-adapter node ./src/index.js
