"""
Minimal .env loader to propagate top-level configuration into Python CLIs.

We avoid adding a dependency on python-dotenv; this parser is intentionally
small and tolerates blank lines and comments. Existing environment variables
are left intact (we only set defaults) so callers can still override values.
"""

from __future__ import annotations

import os
from pathlib import Path


def _find_env_path() -> Path | None:
    """Return the first .env found walking common roots."""

    candidates = [
        Path.cwd() / ".env",
        Path(__file__).resolve().parent.parent / ".env",
    ]
    for path in candidates:
        if path.is_file():
            return path
    return None


def load_dotenv(path: str | Path | None = None) -> None:
    """Load key=value pairs from .env into os.environ if not already set."""

    # Allow callers (e.g., dockerized services) to opt-out and rely solely on
    # their runtime environment.
    if os.getenv("SKIP_DOTENV"):
        return

    env_path = Path(path) if path else _find_env_path()
    if not env_path or not env_path.is_file():
        return

    for line in env_path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, val = stripped.split("=", 1)
        key = key.strip()
        val = val.strip()
        if (val.startswith('"') and val.endswith('"')) or (
            val.startswith("'") and val.endswith("'")
        ):
            val = val[1:-1]
        os.environ.setdefault(key, val)


__all__ = ["load_dotenv"]
