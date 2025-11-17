from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


class CodexAuthError(RuntimeError):
    """Raised when the Codex MCP backend cannot find usable API credentials."""


def _auth_json_path() -> Path:
    raw = os.getenv("CODEX_AUTH_JSON")
    if raw:
        return Path(raw).expanduser()
    codex_home = os.getenv("CODEX_HOME")
    if codex_home:
        return Path(codex_home).expanduser().resolve() / "auth.json"
    home = Path.home()
    return home / ".codex/auth.json"


def _load_auth_file() -> dict[str, Any] | None:
    path = _auth_json_path()
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning("Failed to parse %s: %s", path, exc)
        return None


def get_stored_api_key() -> str | None:
    data = _load_auth_file()
    if not data:
        return None
    value = data.get("OPENAI_API_KEY")
    if isinstance(value, str) and value.strip():
        return value.strip()
    # older CLI versions may store it under tokens.api_key
    tokens = data.get("tokens") or {}
    if isinstance(tokens, dict):
        api_key = tokens.get("api_key")
        if isinstance(api_key, str) and api_key.strip():
            return api_key.strip()
    return None


def get_codex_org_id() -> str | None:
    data = _load_auth_file()
    if not data:
        return None
    orgs = data.get("organizations") or []
    if isinstance(orgs, list) and orgs:
        first = orgs[0]
        if isinstance(first, dict):
            value = first.get("id")
            if value:
                return str(value)
    return None


def ensure_openai_credentials() -> bool:
    if os.getenv("OPENAI_API_KEY"):
        return True
    api_key = get_stored_api_key()
    if api_key:
        os.environ.setdefault("OPENAI_API_KEY", api_key)
        org = os.getenv("OPENAI_ORG_ID") or get_codex_org_id()
        if org:
            os.environ.setdefault("OPENAI_ORG_ID", org)
        return True
    return False
