#!/usr/bin/env sh
set -eu

DEFAULT_BASE_URL="https://github.com/m4xx3d0ut/necronomicon/releases/latest/download"
BASE_URL="${NECRONOMICON_INSTALL_BASE_URL:-$DEFAULT_BASE_URL}"
ARCHIVE_NAME="${NECRONOMICON_WHEELHOUSE_ARCHIVE:-necronomicon-wheelhouse.tar.gz}"
FORCE_STANDALONE="${NECRONOMICON_FORCE_STANDALONE:-0}"
INSTALL_DIR="${NECRONOMICON_INSTALL_DIR:-${XDG_DATA_HOME:-$HOME/.local/share}/necronomicon}"
BIN_DIR="${NECRONOMICON_BIN_DIR:-$HOME/.local/bin}"

log() {
  printf '%s\n' "$*"
}

fail() {
  printf 'necronomicon install: %s\n' "$*" >&2
  exit 1
}

need_cmd() {
  command -v "$1" >/dev/null 2>&1 || fail "missing required command: $1"
}

fetch() {
  url="$1"
  dest="$2"
  if command -v curl >/dev/null 2>&1; then
    curl -fsSL "$url" -o "$dest"
  elif command -v wget >/dev/null 2>&1; then
    wget -q "$url" -O "$dest"
  else
    fail "missing curl or wget"
  fi
}

python_bin="${PYTHON:-python3}"
need_cmd "$python_bin"
need_cmd mktemp
need_cmd tar
"$python_bin" - <<'PY' || fail "Python 3.10 or newer is required"
import sys
raise SystemExit(0 if sys.version_info >= (3, 10) else 1)
PY

tmp_dir="$(mktemp -d)"
cleanup() {
  rm -rf "$tmp_dir"
}
trap cleanup EXIT INT TERM

archive="$tmp_dir/$ARCHIVE_NAME"
wheelhouse="$tmp_dir/wheelhouse"
log "Downloading Necronomicon wheelhouse from $BASE_URL/$ARCHIVE_NAME"
fetch "$BASE_URL/$ARCHIVE_NAME" "$archive"
mkdir -p "$wheelhouse"
tar -xzf "$archive" -C "$wheelhouse"
if [ -d "$wheelhouse/necronomicon-wheelhouse" ]; then
  wheelhouse="$wheelhouse/necronomicon-wheelhouse"
else
  set -- "$wheelhouse"/*
  if [ "$#" -eq 1 ] && [ -d "$1" ]; then
    wheelhouse="$1"
  fi
fi

if [ "${VIRTUAL_ENV:-}" != "" ] && [ "$FORCE_STANDALONE" != "1" ]; then
  target_python="$VIRTUAL_ENV/bin/python"
  install_mode="active-venv"
else
  target_python="$INSTALL_DIR/venv/bin/python"
  install_mode="standalone"
  mkdir -p "$INSTALL_DIR"
  "$python_bin" -m venv "$INSTALL_DIR/venv" || fail "failed to create venv; install the Python venv package or activate an existing venv"
fi

package_spec="necronomicon"
for candidate in "$wheelhouse"/necronomicon-*.whl; do
  [ -f "$candidate" ] || continue
  wheel_base="$(basename "$candidate")"
  package_version="${wheel_base#necronomicon-}"
  package_version="${package_version%%-*}"
  if [ "$package_version" != "" ]; then
    package_spec="necronomicon==$package_version"
  fi
  break
done

"$target_python" -m pip install --upgrade pip >/dev/null
if ! "$target_python" -m pip install --no-compile --no-index --find-links "$wheelhouse" "$package_spec"; then
  log ""
  log "Bundled wheelhouse install failed; retrying with package index access for platform-specific wheels."
  "$target_python" -m pip install --no-compile --find-links "$wheelhouse" "$package_spec"
fi

if [ "$install_mode" = "standalone" ]; then
  mkdir -p "$BIN_DIR"
  cat >"$BIN_DIR/necronomicon-pbx-web" <<EOF
#!/usr/bin/env sh
if [ "\$#" -eq 0 ]; then
  exec "$target_python" -m uvicorn server.app:app --host "\${BACKEND_HOST:-0.0.0.0}" --port "\${BACKEND_PORT:-8800}"
fi
exec "$target_python" -m uvicorn server.app:app "\$@"
EOF
  chmod +x "$BIN_DIR/necronomicon-pbx-web"
  case ":$PATH:" in
    *":$BIN_DIR:"*) ;;
    *)
      log ""
      log "Add Necronomicon to your PATH:"
      log "  export PATH=\"$BIN_DIR:\$PATH\""
      ;;
  esac
fi

web_cmd="$target_python -m uvicorn server.app:app"
if command -v necronomicon-pbx-web >/dev/null 2>&1; then
  web_cmd="necronomicon-pbx-web"
fi

log ""
log "Necronomicon installed ($install_mode)."
log "Configure AGENT_PBX_URL and AGENT_PBX_TOKEN before starting the web UI."
log "Run with: $web_cmd"
