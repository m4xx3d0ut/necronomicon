from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from sqlalchemy import (
    Column,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    and_,
    delete,
    func,
    insert,
    select,
    text,
    update,
)
from sqlalchemy.engine import Engine, Row

from .db_engine import get_app_engine, reset_app_engine
from .workspaces import (
    ensure_pm_workspace,
    link_repo_into_workspace,
    slugify_workspace_name,
)

# --------------------------------------------------------------------------- #
# Engine + schema
# --------------------------------------------------------------------------- #

_metadata = MetaData()

messages = Table(
    "messages",
    _metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("ts", String, nullable=False),
    Column("room", String, nullable=False),
    Column("role", String, nullable=False),
    Column("message", Text, nullable=False),
    Column("context", Text),
)

agents = Table(
    "agents",
    _metadata,
    Column("room", String, primary_key=True),
    Column("kind", String, nullable=False),  # 'pm' | 'dev'
    Column("label", String),
    Column("path", String),
    Column("created_ts", String, nullable=False),
)

events = Table(
    "events",
    _metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("ts", String, nullable=False),
    Column("room", String, nullable=False),
    Column("type", String, nullable=False),
    Column("text", Text),
)

settings = Table(
    "settings",
    _metadata,
    Column("room", String, primary_key=True),
    Column("key", String, primary_key=True),
    Column("value", Text),
)

tasks = Table(
    "tasks",
    _metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("room", String, nullable=False),
    Column("source_doc", Text),
    Column("seq", Integer, nullable=False),
    Column("title", Text, nullable=False),
    Column("detail", Text, nullable=False),
    Column("status", String, nullable=False),
    Column("last_error", Text),
    Column("retry_count", Integer, nullable=False, default=0),
    Column("last_output", Text),
    Column("created_ts", String, nullable=False),
    Column("updated_ts", String, nullable=False),
    Column("agent_label", String),
    Column("target_room", String),
    Column("target_path", Text),
    Column("block_seq", Integer),
    Column("parent_path", Text),
    Column("depends_on", Text),
    Column("source_schema", Text),
)


DATABASE_URL = os.getenv("APP_DATABASE_URL") or os.getenv("DATABASE_URL")
DB_PATH = (
    Path(os.getenv("DB_PATH", "var/data.db")).resolve()
    if not DATABASE_URL
    else Path(f"{DATABASE_URL}")
)


def _engine() -> Engine:
    return get_app_engine()


def init_db() -> None:
    """Create tables if they do not exist."""

    _metadata.create_all(_engine())


def set_db_path(path: str | Path) -> None:
    """Point the app DB at a different sqlite file (used in tests)."""

    os.environ["DB_PATH"] = str(Path(path).resolve())
    # Ensure explicit sqlite override takes precedence over APP_DATABASE_URL.
    os.environ.pop("APP_DATABASE_URL", None)
    os.environ.pop("DATABASE_URL", None)
    reset_app_engine()
    global DB_PATH, DATABASE_URL
    DATABASE_URL = os.getenv("APP_DATABASE_URL") or os.getenv("DATABASE_URL")
    DB_PATH = Path(os.environ["DB_PATH"]).resolve()
    _metadata.create_all(_engine())


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _row_exists(stmt) -> bool:
    with _engine().connect() as cx:
        row = cx.execute(stmt).fetchone()
        return row is not None


def _pm_workspace_path() -> Path | None:
    try:
        agent = get_agent("pm")
        if not agent:
            return None
        p = agent["path"]
        return Path(p).expanduser().resolve() if p else None
    except Exception:
        return None


# --------------------------------------------------------------------------- #
# Agents
# --------------------------------------------------------------------------- #


def ensure_default_agents() -> None:
    """Ensure baseline PM agent exists; Dev must be user-created."""

    ts = now_iso()
    with _engine().begin() as cx:
        cur = cx.execute(select(agents.c.path).where(agents.c.room == "pm"))
        row = cur.fetchone()
        if row is None:
            path_value = ensure_pm_workspace("pm", "PM Agent")
            cx.execute(
                insert(agents).values(
                    room="pm",
                    kind="pm",
                    label="PM Agent",
                    path=path_value,
                    created_ts=ts,
                )
            )
        else:
            existing_path = row[0]
            if existing_path:
                try:
                    normalized = ensure_pm_workspace("pm", "PM Agent", existing_path)
                except ValueError:
                    normalized = ensure_pm_workspace("pm", "PM Agent")
            else:
                normalized = ensure_pm_workspace("pm", "PM Agent")
            if existing_path != normalized:
                cx.execute(
                    update(agents).where(agents.c.room == "pm").values(path=normalized)
                )


def _room_exists(room: str) -> bool:
    return _row_exists(select(agents.c.room).where(agents.c.room == room).limit(1))


def next_dev_room() -> str:
    i = 0
    while True:
        room = "dev" if i == 0 else f"dev{i}"
        if not _room_exists(room):
            return room
        i += 1


def add_agent(
    kind: str = "dev",
    room: str | None = None,
    label: str | None = None,
    path: str | None = None,
) -> str:
    kind = kind if kind in {"pm", "dev"} else "dev"
    requested_path = path
    if not room:
        room = next_dev_room() if kind == "dev" else "pm"
        if _room_exists(room):
            j = 1
            while _room_exists(f"{room}{j}"):
                j += 1
            room = f"{room}{j}"
    final_path = (requested_path or ".").strip() or "."
    if kind == "pm":
        final_path = ensure_pm_workspace(room, label, requested_path)

    ts = now_iso()
    with _engine().begin() as cx:
        cx.execute(
            insert(agents).values(
                room=room,
                kind=kind,
                label=label,
                path=final_path,
                created_ts=ts,
            )
        )
    return room


def update_agent_path(room: str, path: str) -> None:
    with _engine().begin() as cx:
        cx.execute(update(agents).where(agents.c.room == room).values(path=path))


def list_agents(include_archived: bool = False) -> List[Row]:
    archived_val = func.coalesce(settings.c.value, "0").label("archived")
    join_stmt = agents.outerjoin(
        settings,
        and_(settings.c.room == agents.c.room, settings.c.key == "archived"),
    )
    stmt = (
        select(
            agents.c.room,
            agents.c.kind,
            agents.c.label,
            agents.c.path,
            archived_val,
        )
        .select_from(join_stmt)
        .order_by(agents.c.created_ts.asc())
    )
    if not include_archived:
        stmt = stmt.where(func.coalesce(settings.c.value, "0") != "1")

    with _engine().connect() as cx:
        rows = cx.execute(stmt).fetchall()
        return [row._mapping if hasattr(row, "_mapping") else row for row in rows]


def get_agent(room: str) -> Optional[Row]:
    with _engine().connect() as cx:
        row = cx.execute(
            select(agents.c.room, agents.c.kind, agents.c.label, agents.c.path).where(
                agents.c.room == room
            )
        ).fetchone()
        if row is None:
            return None
        return row._mapping if hasattr(row, "_mapping") else row


def get_agent_by_label(label: str) -> Optional[Row]:
    lname = (label or "").strip().lower()
    if not lname:
        return None
    with _engine().connect() as cx:
        row = cx.execute(
            select(agents.c.room, agents.c.kind, agents.c.label, agents.c.path)
            .where(
                (func.lower(agents.c.room) == lname)
                | (func.lower(func.coalesce(agents.c.label, "")) == lname)
            )
            .limit(1)
        ).fetchone()
        if row is None:
            return None
        return row._mapping if hasattr(row, "_mapping") else row


def ensure_dev_agents_for_paths(paths: list[str | Path]) -> int:
    """Seed DEV agents for the given filesystem paths if missing."""

    if not paths:
        return 0
    pm_ws = _pm_workspace_path() or Path(ensure_pm_workspace("pm", "PM Agent"))

    with _engine().begin() as cx:
        cur = cx.execute(
            select(agents.c.path).where(
                agents.c.kind == "dev", agents.c.path.isnot(None)
            )
        )
        existing = set()
        for row in cur.fetchall():
            try:
                existing.add(str(Path(row[0]).expanduser().resolve()))
            except Exception:
                existing.add(str(row[0]))

        created = 0
        for p in paths:
            try:
                repo_root = Path(p).expanduser().resolve()
                if not repo_root.exists() or not repo_root.is_dir():
                    continue
                alias = slugify_workspace_name(repo_root.name or "repo")
                link_repo_into_workspace(pm_ws, repo_root, alias)
                normalized = str(repo_root)
                if normalized in existing:
                    continue
                cx.execute(
                    insert(agents).values(
                        room=next_dev_room(),
                        kind="dev",
                        label=repo_root.name,
                        path=normalized,
                        created_ts=now_iso(),
                    )
                )
                existing.add(normalized)
                created += 1
            except Exception:
                continue
    return created


def agent_exists(room: str) -> bool:
    return _room_exists(room)


def archive_agent(room: str) -> None:
    if not agent_exists(room):
        return
    set_setting(room, "archived", "1")
    add_event(room, "archived", f"Agent {room} archived")


def unarchive_agent(room: str) -> None:
    if not agent_exists(room):
        return
    set_setting(room, "archived", "0")
    add_event(room, "unarchived", f"Agent {room} unarchived")


def delete_agent(room: str) -> None:
    if room == "pm":
        return
    with _engine().begin() as cx:
        cx.execute(delete(messages).where(messages.c.room == room))
        cx.execute(delete(events).where(events.c.room == room))
        cx.execute(delete(tasks).where(tasks.c.room == room))
        cx.execute(delete(settings).where(settings.c.room == room))
        cx.execute(delete(agents).where(agents.c.room == room))


# --------------------------------------------------------------------------- #
# Settings
# --------------------------------------------------------------------------- #


def set_setting(room: str, key: str, value: str) -> None:
    stmt = text(
        """
        INSERT INTO settings(room, key, value) VALUES(:room, :key, :value)
        ON CONFLICT(room, key) DO UPDATE SET value=excluded.value
        """
    )
    with _engine().begin() as cx:
        cx.execute(stmt, {"room": room, "key": key, "value": value})


def get_settings(room: str) -> dict:
    with _engine().connect() as cx:
        cur = cx.execute(
            select(settings.c.key, settings.c.value).where(settings.c.room == room)
        )
        return {row[0]: row[1] for row in cur.fetchall()}


def get_setting(room: str, key: str) -> Optional[str]:
    with _engine().connect() as cx:
        row = cx.execute(
            select(settings.c.value).where(
                settings.c.room == room, settings.c.key == key
            )
        ).fetchone()
        return row[0] if row else None


# --------------------------------------------------------------------------- #
# Messages & events
# --------------------------------------------------------------------------- #


def add_message(
    room: str, role: str, message: str, context: Optional[str] = None
) -> None:
    with _engine().begin() as cx:
        cx.execute(
            insert(messages).values(
                ts=now_iso(),
                room=room,
                role=role,
                message=message,
                context=context,
            )
        )


def add_event(room: str, type_: str, text_value: Optional[str]) -> None:
    with _engine().begin() as cx:
        cx.execute(
            insert(events).values(ts=now_iso(), room=room, type=type_, text=text_value)
        )


def recent_messages(room: str, limit: int = 50) -> List[Row]:
    stmt = (
        select(
            messages.c.ts,
            messages.c.room,
            messages.c.role,
            messages.c.message,
            messages.c.context,
        )
        .where(messages.c.room == room)
        .order_by(messages.c.id.desc())
        .limit(limit)
    )
    with _engine().connect() as cx:
        rows = cx.execute(stmt).fetchall()
        mapped = [row._mapping if hasattr(row, "_mapping") else row for row in rows]
        return list(reversed(mapped))


def recent_events(room: str, limit: int = 50) -> List[Row]:
    stmt = (
        select(events.c.ts, events.c.room, events.c.type, events.c.text)
        .where(events.c.room == room)
        .order_by(events.c.id.desc())
        .limit(limit)
    )
    with _engine().connect() as cx:
        rows = cx.execute(stmt).fetchall()
        mapped = [row._mapping if hasattr(row, "_mapping") else row for row in rows]
        return list(reversed(mapped))


def message_count(room: str) -> int:
    with _engine().connect() as cx:
        row = cx.execute(
            select(func.count()).select_from(messages).where(messages.c.room == room)
        ).fetchone()
        return int(row[0] if row else 0)


def messages_chunk(room: str, skip: int, limit: int = 20) -> List[Row]:
    stmt = (
        select(
            messages.c.id,
            messages.c.ts,
            messages.c.room,
            messages.c.role,
            messages.c.message,
            messages.c.context,
        )
        .where(messages.c.room == room)
        .order_by(messages.c.id.desc())
        .limit(limit)
        .offset(skip)
    )
    with _engine().connect() as cx:
        rows = cx.execute(stmt).fetchall()
        mapped = [row._mapping if hasattr(row, "_mapping") else row for row in rows]
        return list(reversed(mapped))


def clear_history(room: str) -> None:
    with _engine().begin() as cx:
        cx.execute(delete(messages).where(messages.c.room == room))
        cx.execute(delete(events).where(events.c.room == room))


def clear_all_history() -> None:
    """Delete all messages and events (test helper)."""

    with _engine().begin() as cx:
        cx.execute(delete(messages))
        cx.execute(delete(events))


def recent_timeline(room: str, limit: int = 100) -> List[Row]:
    stmt = text(
        """
        SELECT ts, 'msg' AS kind, role, NULL AS type, message AS text, context
        FROM messages WHERE room=:room
        UNION ALL
        SELECT ts, 'evt' AS kind, NULL AS role, type, text, NULL AS context
        FROM events WHERE room=:room
        ORDER BY ts ASC LIMIT :limit
        """
    )
    with _engine().connect() as cx:
        return cx.execute(stmt, {"room": room, "limit": limit}).fetchall()


def timeline_chunk(room: str, skip: int, limit: int = 50) -> List[Row]:
    stmt = text(
        """
        SELECT ts, kind, role, type, text, context FROM (
          SELECT ts, 'msg' AS kind, role, NULL AS type, message AS text, context
          FROM messages WHERE room=:room
          UNION ALL
          SELECT ts, 'evt' AS kind, NULL AS role, type, text, NULL AS context
          FROM events WHERE room=:room
        ) ORDER BY ts DESC LIMIT :limit OFFSET :offset
        """
    )
    with _engine().connect() as cx:
        rows = cx.execute(
            stmt, {"room": room, "limit": limit, "offset": skip}
        ).fetchall()
        return list(reversed(rows))


def timeline_count(room: str) -> int:
    stmt = text(
        """
        SELECT (
          (SELECT COUNT(1) FROM messages WHERE room=:room) +
          (SELECT COUNT(1) FROM events WHERE room=:room)
        ) AS c
        """
    )
    with _engine().connect() as cx:
        row = cx.execute(stmt, {"room": room}).fetchone()
        return int(row[0]) if row else 0


# --------------------------------------------------------------------------- #
# Tasks
# --------------------------------------------------------------------------- #


def add_tasks(room: str, source_doc: str, items: List[dict]) -> None:
    ts = now_iso()
    with _engine().begin() as cx:
        for i, it in enumerate(items, start=1):
            cx.execute(
                insert(tasks).values(
                    room=room,
                    source_doc=source_doc,
                    seq=i,
                    title=it.get("title", f"Task {i}"),
                    detail=it.get("detail", it.get("title", "")),
                    status="todo",
                    last_error=None,
                    retry_count=0,
                    last_output=None,
                    created_ts=ts,
                    updated_ts=ts,
                    agent_label=None,
                    target_room=None,
                    target_path=None,
                    block_seq=None,
                    parent_path=None,
                    depends_on=None,
                    source_schema=None,
                )
            )


def add_tasks_with_meta(room: str, source_doc: str, items: List[dict]) -> None:
    ts = now_iso()
    with _engine().begin() as cx:
        for i, it in enumerate(items, start=1):
            depends = it.get("depends_on") or []
            if isinstance(depends, list):
                try:
                    import json as _json

                    depends_val = _json.dumps(depends)
                except Exception:
                    depends_val = None
            else:
                depends_val = str(depends)
            seq_val = it.get("seq", i)
            cx.execute(
                insert(tasks).values(
                    room=room,
                    source_doc=source_doc,
                    seq=seq_val,
                    title=it.get("title", f"Task {i}"),
                    detail=it.get("detail", it.get("title", "")),
                    status=it.get("status", "todo"),
                    last_error=it.get("last_error"),
                    retry_count=it.get("retry_count", 0),
                    last_output=it.get("last_output"),
                    created_ts=ts,
                    updated_ts=ts,
                    agent_label=it.get("agent_label"),
                    target_room=it.get("target_room"),
                    target_path=it.get("target_path"),
                    block_seq=it.get("block_seq"),
                    parent_path=it.get("parent_path"),
                    depends_on=depends_val,
                    source_schema=it.get("source_schema"),
                )
            )


def add_single_task(room: str, source_doc: str, title: str, detail: str) -> int:
    ts = now_iso()
    with _engine().begin() as cx:
        cur = cx.execute(
            select(func.coalesce(func.max(tasks.c.seq), 0)).where(tasks.c.room == room)
        )
        next_seq = int(cur.scalar_one() or 0) + 1
        res = cx.execute(
            insert(tasks)
            .values(
                room=room,
                source_doc=source_doc,
                seq=next_seq,
                title=title,
                detail=detail,
                status="todo",
                last_error=None,
                retry_count=0,
                last_output=None,
                created_ts=ts,
                updated_ts=ts,
            )
            .returning(tasks.c.id)
        )
        task_id = int(res.scalar_one())
    return task_id


def add_single_task_with_meta(
    room: str,
    source_doc: str,
    title: str,
    detail: str,
    *,
    agent_label: str | None = None,
    target_room: str | None = None,
    target_path: str | None = None,
    status: str = "todo",
    depends_on: list[str] | None = None,
    source_schema: str | None = None,
) -> int:
    ts = now_iso()
    depends_val = None
    if depends_on:
        try:
            import json as _json

            depends_val = _json.dumps(depends_on)
        except Exception:
            depends_val = None

    with _engine().begin() as cx:
        cur = cx.execute(
            select(func.coalesce(func.max(tasks.c.seq), 0)).where(tasks.c.room == room)
        )
        next_seq = int(cur.scalar_one() or 0) + 1
        res = cx.execute(
            insert(tasks)
            .values(
                room=room,
                source_doc=source_doc,
                seq=next_seq,
                title=title,
                detail=detail,
                status=status,
                last_error=None,
                retry_count=0,
                last_output=None,
                created_ts=ts,
                updated_ts=ts,
                agent_label=agent_label,
                target_room=target_room,
                target_path=target_path,
                source_schema=source_schema,
                depends_on=depends_val,
            )
            .returning(tasks.c.id)
        )
        task_id = int(res.scalar_one())
    return task_id


def list_tasks(room: str) -> List[Row]:
    stmt = (
        select(
            tasks.c.id,
            tasks.c.room,
            tasks.c.source_doc,
            tasks.c.seq,
            tasks.c.title,
            tasks.c.detail,
            tasks.c.status,
            tasks.c.last_error,
            tasks.c.retry_count,
            tasks.c.last_output,
            tasks.c.agent_label,
            tasks.c.target_room,
            tasks.c.target_path,
            tasks.c.block_seq,
            tasks.c.parent_path,
            tasks.c.depends_on,
            tasks.c.source_schema,
        )
        .where(tasks.c.room == room)
        .order_by(tasks.c.seq.asc())
    )
    with _engine().connect() as cx:
        rows = cx.execute(stmt).fetchall()
        return [row._mapping if hasattr(row, "_mapping") else row for row in rows]


def next_pending_task(room: str) -> Optional[Row]:
    stmt = (
        select(tasks.c.id, tasks.c.title, tasks.c.detail)
        .where(tasks.c.room == room, tasks.c.status.in_(["todo", "retry"]))
        .order_by(tasks.c.seq.asc())
        .limit(1)
    )
    with _engine().connect() as cx:
        row = cx.execute(stmt).fetchone()
        if row is None:
            return None
        return row._mapping if hasattr(row, "_mapping") else row


def set_task_status(task_id: int, status: str, err: Optional[str] = None) -> None:
    ts = now_iso()
    with _engine().begin() as cx:
        cx.execute(
            update(tasks)
            .where(tasks.c.id == task_id)
            .values(status=status, last_error=err, updated_ts=ts)
        )
        try:
            cur = cx.execute(
                select(tasks.c.room, tasks.c.title).where(tasks.c.id == task_id)
            )
            row = cur.fetchone()
            if row:
                room = row["room"]
                title = row["title"] or f"task:{task_id}"
                text_val = f"[task:{task_id}] {title} → {status}"
                cx.execute(
                    insert(events).values(
                        ts=ts, room=room, type="status", text=text_val
                    )
                )
        except Exception:
            pass


def clear_tasks(room: str) -> None:
    with _engine().begin() as cx:
        cx.execute(delete(tasks).where(tasks.c.room == room))


def clear_all_tasks() -> None:
    """Remove all tasks across rooms (test helper)."""

    with _engine().begin() as cx:
        cx.execute(delete(tasks))


def pending_count(room: str) -> int:
    stmt = (
        select(func.count())
        .select_from(tasks)
        .where(
            tasks.c.room == room, tasks.c.status.in_(["todo", "retry", "in_progress"])
        )
    )
    with _engine().connect() as cx:
        row = cx.execute(stmt).fetchone()
        return int(row[0] if row else 0)


def tasks_counts(room: str) -> dict:
    stmt = (
        select(tasks.c.status, func.count().label("c"))
        .where(tasks.c.room == room)
        .group_by(tasks.c.status)
    )
    with _engine().connect() as cx:
        out = {"todo": 0, "in_progress": 0, "retry": 0, "done": 0, "failed": 0}
        for row in cx.execute(stmt).fetchall():
            out[row[0]] = int(row[1])
        return out


def failed_tasks(room: str, limit: int = 5, offset: int = 0) -> List[Row]:
    stmt = (
        select(tasks.c.id, tasks.c.seq, tasks.c.title, tasks.c.status)
        .where(tasks.c.room == room, tasks.c.status == "failed")
        .order_by(tasks.c.updated_ts.desc())
        .limit(limit)
        .offset(offset)
    )
    with _engine().connect() as cx:
        rows = cx.execute(stmt).fetchall()
        return [row._mapping if hasattr(row, "_mapping") else row for row in rows]


def last_message(room: str) -> Optional[Row]:
    stmt = (
        select(messages.c.id, messages.c.role, messages.c.message)
        .where(messages.c.room == room)
        .order_by(messages.c.id.desc())
        .limit(1)
    )
    with _engine().connect() as cx:
        row = cx.execute(stmt).fetchone()
        if row is None:
            return None
        return row._mapping if hasattr(row, "_mapping") else row


def set_task_output(task_id: int, output: str) -> None:
    with _engine().begin() as cx:
        cx.execute(
            update(tasks)
            .where(tasks.c.id == task_id)
            .values(last_output=output, updated_ts=now_iso())
        )


def get_task(task_id: int) -> Optional[Row]:
    stmt = select(
        tasks.c.id,
        tasks.c.room,
        tasks.c.title,
        tasks.c.detail,
        tasks.c.status,
        tasks.c.retry_count,
        tasks.c.last_error,
        tasks.c.last_output,
        tasks.c.agent_label,
        tasks.c.target_room,
        tasks.c.target_path,
        tasks.c.block_seq,
        tasks.c.parent_path,
        tasks.c.depends_on,
        tasks.c.source_schema,
    ).where(tasks.c.id == task_id)
    with _engine().connect() as cx:
        row = cx.execute(stmt).fetchone()
        if row is None:
            return None
        return row._mapping if hasattr(row, "_mapping") else row


def inc_task_retry(task_id: int) -> int:
    with _engine().begin() as cx:
        res = cx.execute(
            update(tasks)
            .where(tasks.c.id == task_id)
            .values(retry_count=tasks.c.retry_count + 1, updated_ts=now_iso())
            .returning(tasks.c.retry_count)
        )
        return int(res.scalar_one())


def get_task_output(task_id: int) -> Optional[str]:
    with _engine().connect() as cx:
        row = cx.execute(
            select(tasks.c.last_output).where(tasks.c.id == task_id)
        ).fetchone()
        return row[0] if row else None


def ensure_dev_paths(default_path: str | None = ".") -> None:
    if os.getenv("SKIP_DB_INIT") == "1":
        return
    if default_path is None:
        return
    default_path = default_path.strip()
    if not default_path:
        return
    with _engine().begin() as cx:
        cx.execute(
            update(agents)
            .where(agents.c.kind == "dev")
            .where((agents.c.path.is_(None)) | (agents.c.path == ""))
            .values(path=default_path)
        )
