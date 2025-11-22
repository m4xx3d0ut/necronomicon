#!/usr/bin/env bash
# Lightweight wrapper to apply unified diffs from stdin using the system patch tool.
# Usage: cat <<'PATCH' | tools/apply_patch.sh
# (diff here)
# PATCH
set -euo pipefail

PATCH_CMD="patch -p0"
# Allow overriding patch flags if needed
if [[ ${PATCH_FLAGS-} ]]; then
  PATCH_CMD="patch ${PATCH_FLAGS}"
fi

${PATCH_CMD} --force --input -
