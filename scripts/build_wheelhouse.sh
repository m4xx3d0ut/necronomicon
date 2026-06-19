#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUT_DIR="${ROOT_DIR}/dist/necronomicon-wheelhouse"
PYTHON_BIN="${PYTHON_BIN:-python3}"

usage() {
  cat <<'EOF'
usage: scripts/build_wheelhouse.sh [--out PATH] [--python PYTHON]

Build a local wheelhouse containing necronomicon and its Python dependencies.

Install with:
  python -m pip install --no-index --find-links <wheelhouse> necronomicon
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --out)
      OUT_DIR="$2"
      shift 2
      ;;
    --python)
      PYTHON_BIN="$2"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "unknown argument: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

OUT_PARENT="$(mkdir -p "$(dirname "$OUT_DIR")" && cd "$(dirname "$OUT_DIR")" && pwd)"
OUT_DIR="${OUT_PARENT}/$(basename "$OUT_DIR")"
ARCHIVE="${OUT_PARENT}/necronomicon-wheelhouse.tar.gz"
INSTALLER="${OUT_PARENT}/install-necronomicon.sh"

rm -rf "$OUT_DIR" "$ARCHIVE" "$INSTALLER" "${ROOT_DIR}/build"
mkdir -p "$OUT_DIR"

"${PYTHON_BIN}" -m pip wheel --wheel-dir "$OUT_DIR" "$ROOT_DIR"

cat >"${OUT_DIR}/INSTALL.txt" <<EOF
Install Necronomicon from this wheelhouse:

  python -m pip install --no-index --find-links ${OUT_DIR} necronomicon

Run locally:

  python -m uvicorn server.app:app --host 0.0.0.0 --port 8800
EOF

echo "wheelhouse: ${OUT_DIR}"
tar -C "$(dirname "$OUT_DIR")" -czf "$ARCHIVE" "$(basename "$OUT_DIR")"
echo "archive: ${ARCHIVE}"
cp "${ROOT_DIR}/scripts/install-necronomicon.sh" "$INSTALLER"
chmod +x "$INSTALLER"
echo "installer: ${INSTALLER}"
