#!/usr/bin/env bash
set -Eeuo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")"/.. && pwd)"
cd "$ROOT_DIR"

CACHE_DIR="${PRE_COMMIT_HOME:-$ROOT_DIR/.pre-commit-cache}"
mkdir -p "$CACHE_DIR"
export PRE_COMMIT_HOME="$CACHE_DIR"

if [[ -x "$ROOT_DIR/.venv/bin/pre-commit" ]]; then
  PRECOMMIT_BIN="$ROOT_DIR/.venv/bin/pre-commit"
else
  PRECOMMIT_BIN="pre-commit"
fi

echo "[pre-commit] cache directory: $PRE_COMMIT_HOME"
"$PRECOMMIT_BIN" run --all-files "$@"
