from __future__ import annotations

import os
import tempfile
from functools import lru_cache
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine


def _ensure_writable(path: Path) -> Path:
    """
    Return a writable path; if the requested location isn't writable (common in
    PM review sandboxes), fall back to a temp-owned directory.
    """

    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch(exist_ok=True)
        with path.open("a", encoding="utf-8"):
            pass
        return path
    except Exception:
        fallback_root = Path(
            os.getenv("DB_FALLBACK_ROOT") or tempfile.gettempdir()
        ).expanduser()
        fallback = (fallback_root / "core-dev-pm-chat-htmx" / path.name).resolve()
        fallback.parent.mkdir(parents=True, exist_ok=True)
        return fallback


def _sqlite_url(path: Path) -> str:
    return f"sqlite:///{path}"


def _build_engine(url: str) -> Engine:
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    return create_engine(
        url,
        echo=False,
        future=True,
        pool_pre_ping=True,
        connect_args=connect_args,
    )


@lru_cache(maxsize=1)
def get_app_engine() -> Engine:
    """Engine for chat/events/tasks database."""

    url = os.getenv("APP_DATABASE_URL") or os.getenv("DATABASE_URL")
    if url:
        return _build_engine(url)

    db_path = _ensure_writable(Path(os.getenv("DB_PATH", "var/data.db")).resolve())
    return _build_engine(_sqlite_url(db_path))


@lru_cache(maxsize=1)
def get_task_registry_engine() -> Engine:
    """Engine for structured task registry state."""

    url = os.getenv("TASK_REGISTRY_DATABASE_URL")
    if url:
        return _build_engine(url)

    fallback = _ensure_writable(
        Path(os.getenv("TASK_REGISTRY_DB_PATH", "var/task_registry.db")).resolve()
    )
    return _build_engine(_sqlite_url(fallback))


def reset_app_engine() -> None:
    engine = get_app_engine()
    engine.dispose()
    get_app_engine.cache_clear()


def reset_task_registry_engine() -> None:
    engine = get_task_registry_engine()
    engine.dispose()
    get_task_registry_engine.cache_clear()
