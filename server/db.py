from __future__ import annotations

import os
import sqlite3
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from .workspaces import (
    ensure_pm_workspace,
    link_repo_into_workspace,
    slugify_workspace_name,
)


def _fallback_db_path() -> Path:
    root = Path(os.getenv("DB_FALLBACK_ROOT") or tempfile.gettempdir())
    return (root / "core-dev-pm-chat-htmx" / "data.db").expanduser().resolve()


def _ensure_writable(path: Path) -> Path:
    """
    Return a writable path; if the requested location isn't writable (common in
    PM review sandboxes), fall back to a temp-owned directory.
    """

    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch(exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write("")
        return path
    except Exception:
        fallback = _fallback_db_path()
        fallback.parent.mkdir(parents=True, exist_ok=True)
        return fallback


DB_PATH = _ensure_writable(Path(os.getenv("DB_PATH", "var/data.db")).resolve())

_conn: Optional[sqlite3.Connection] = None


def set_db_path(path: str | Path) -> None:
    global DB_PATH, _conn
    new_path = Path(path).resolve()
    new_path.parent.mkdir(parents=True, exist_ok=True)
    if _conn is not None:
        try:
            _conn.close()
        except Exception:
            pass
        _conn = None
    DB_PATH = new_path


def _get_conn() -> sqlite3.Connection:
    global _conn
    if _conn is None:
        _conn = sqlite3.connect(DB_PATH, check_same_thread=False)
        _conn.row_factory = sqlite3.Row
    return _conn


def init_db() -> None:
    cx = _get_conn()
    cx.execute(
        """
        CREATE TABLE IF NOT EXISTS messages(
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          ts TEXT NOT NULL,
          room TEXT NOT NULL,
          role TEXT NOT NULL,
          message TEXT NOT NULL,
          context TEXT
        )
        """
    )
    cx.execute(
        """
        CREATE TABLE IF NOT EXISTS agents(
          room TEXT PRIMARY KEY,
          kind TEXT NOT NULL, -- 'pm'|'dev'
          label TEXT,
          path TEXT,
          created_ts TEXT NOT NULL
        )
        """
    )
    cx.execute(
        """
        CREATE TABLE IF NOT EXISTS events(
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          ts TEXT NOT NULL,
          room TEXT NOT NULL,
          type TEXT NOT NULL,
          text TEXT
        )
        """
    )
    cx.execute(
        """
        CREATE TABLE IF NOT EXISTS settings(
          room TEXT NOT NULL,
          key TEXT NOT NULL,
          value TEXT,
          PRIMARY KEY(room, key)
        )
        """
    )
    cx.execute(
        """
        CREATE TABLE IF NOT EXISTS tasks(
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          room TEXT NOT NULL,
          source_doc TEXT,
          seq INTEGER NOT NULL,
          title TEXT NOT NULL,
          detail TEXT NOT NULL,
          status TEXT NOT NULL,
          last_error TEXT,
          retry_count INTEGER NOT NULL DEFAULT 0,
          last_output TEXT,
          created_ts TEXT NOT NULL,
          updated_ts TEXT NOT NULL
        )
        """
    )
    # best-effort schema upgrade for last_output
    try:
        cx.execute("ALTER TABLE tasks ADD COLUMN last_output TEXT")
    except Exception:
        pass
    # best-effort schema upgrade for retry_count
    try:
        cx.execute(
            "ALTER TABLE tasks ADD COLUMN retry_count INTEGER NOT NULL DEFAULT 0"
        )
    except Exception:
        pass
    # best-effort schema upgrades for multi-agent Run Spec
    for stmt in [
        "ALTER TABLE tasks ADD COLUMN agent_label TEXT",
        "ALTER TABLE tasks ADD COLUMN target_room TEXT",
        "ALTER TABLE tasks ADD COLUMN target_path TEXT",
        "ALTER TABLE tasks ADD COLUMN block_seq INTEGER",
        "ALTER TABLE tasks ADD COLUMN parent_path TEXT",
        "ALTER TABLE tasks ADD COLUMN depends_on TEXT",
        "ALTER TABLE tasks ADD COLUMN source_schema TEXT",
    ]:
        try:
            cx.execute(stmt)
        except Exception:
            pass
    # best-effort schema upgrade for messages.context
    try:
        cx.execute("ALTER TABLE messages ADD COLUMN context TEXT")
    except Exception:
        pass
    cx.commit()


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def ensure_default_agents() -> None:
    """Ensure baseline PM agent exists; Dev must be user-created."""
    cx = _get_conn()
    ts = now_iso()
    cur = cx.execute("SELECT path FROM agents WHERE room=?", ("pm",))
    row = cur.fetchone()
    if row is None:
        path_value = ensure_pm_workspace("pm", "PM Agent")
        cx.execute(
            (
                "INSERT INTO agents(room,kind,label,path,created_ts) "
                "VALUES(?,?,?,?,?)"
            ),
            ("pm", "pm", "PM Agent", path_value, ts),
        )
    else:
        existing_path = row["path"]
        if existing_path:
            try:
                normalized = ensure_pm_workspace("pm", "PM Agent", existing_path)
            except ValueError:
                normalized = ensure_pm_workspace("pm", "PM Agent")
        else:
            normalized = ensure_pm_workspace("pm", "PM Agent")
        if existing_path != normalized:
            cx.execute(
                "UPDATE agents SET path=? WHERE room=?",
                (normalized, "pm"),
            )
    cx.commit()


def _pm_workspace_path() -> Path | None:
    try:
        agent = get_agent("pm")
        if not agent:
            return None
        p = agent["path"]
        return Path(p).expanduser().resolve() if p else None
    except Exception:
        return None


def ensure_dev_agents_for_paths(paths: list[str | Path]) -> int:
    """Seed DEV agents for the given filesystem paths if missing.

    Each path is mounted into the PM workspace (so PM context stays under
    CODEX_HOME), then a DEV agent is created pointing at the *real* repo path.
    Existing agents with
    the same path are left untouched.
    Returns the number of agents created.
    """
    if not paths:
        return 0
    pm_ws = _pm_workspace_path() or Path(ensure_pm_workspace("pm", "PM Agent"))
    cx = _get_conn()
    # Build a set of existing DEV working paths (normalized)
    cur = cx.execute("SELECT path FROM agents WHERE kind='dev' AND path IS NOT NULL")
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
            # Create a dev agent with label derived from folder name
            cx.execute(
                "INSERT INTO agents(room,kind,label,path,created_ts) VALUES(?,?,?,?,?)",
                (
                    next_dev_room(),
                    "dev",
                    repo_root.name,
                    normalized,
                    now_iso(),
                ),
            )
            existing.add(normalized)
            created += 1
        except Exception:
            continue
    cx.commit()
    return created


def agent_exists(room: str) -> bool:
    cx = _get_conn()
    cur = cx.execute("SELECT 1 FROM agents WHERE room=? LIMIT 1", (room,))
    return cur.fetchone() is not None


def ensure_dev_paths(default_path: str | None = ".") -> None:
    """Backfill missing cwd entries for DEV agents."""
    if os.getenv("SKIP_DB_INIT") == "1":
        return
    if default_path is None:
        return
    default_path = default_path.strip()
    if not default_path:
        return
    cx = _get_conn()
    cx.execute(
        "UPDATE agents SET path=? WHERE kind='dev' AND (path IS NULL OR path='')",
        (default_path,),
    )
    cx.commit()


def list_agents(include_archived: bool = False) -> List[sqlite3.Row]:
    cx = _get_conn()
    if include_archived:
        cur = cx.execute(
            (
                "SELECT a.room, a.kind, a.label, a.path, COALESCE(s.value,'0') AS "
                "archived "
                "FROM agents a "
                "LEFT JOIN settings s ON s.room=a.room AND s.key='archived' "
                "ORDER BY a.created_ts ASC"
            )
        )
    else:
        # Exclude rooms marked archived in settings
        cur = cx.execute(
            (
                "SELECT a.room, a.kind, a.label, a.path, COALESCE(s.value,'0') AS "
                "archived "
                "FROM agents a "
                "LEFT JOIN settings s ON s.room=a.room AND s.key='archived' "
                "WHERE COALESCE(s.value,'0') != '1' ORDER BY a.created_ts ASC"
            )
        )
    return cur.fetchall()


def _room_exists(room: str) -> bool:
    cx = _get_conn()
    cur = cx.execute("SELECT 1 FROM agents WHERE room=?", (room,))
    return cur.fetchone() is not None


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
            # Ensure uniqueness for pm as well
            j = 1
            while _room_exists(f"{room}{j}"):
                j += 1
            room = f"{room}{j}"
    if kind == "dev":
        final_path = (requested_path or ".").strip() or "."
    else:
        final_path = ensure_pm_workspace(room, label, requested_path)
    ts = now_iso()
    cx = _get_conn()
    cx.execute(
        "INSERT INTO agents(room,kind,label,path,created_ts) VALUES(?,?,?,?,?)",
        (room, kind, label, final_path, ts),
    )
    cx.commit()
    return room


def update_agent_path(room: str, path: str) -> None:
    cx = _get_conn()
    cx.execute("UPDATE agents SET path=? WHERE room=?", (path, room))
    cx.commit()


def add_message(
    room: str, role: str, message: str, context: Optional[str] = None
) -> None:
    cx = _get_conn()
    cx.execute(
        "INSERT INTO messages(ts, room, role, message, context) VALUES(?,?,?,?,?)",
        (now_iso(), room, role, message, context),
    )
    cx.commit()


def add_event(room: str, type_: str, text: Optional[str]) -> None:
    cx = _get_conn()
    cx.execute(
        "INSERT INTO events(ts, room, type, text) VALUES(?,?,?,?)",
        (now_iso(), room, type_, text),
    )
    cx.commit()


def archive_agent(room: str) -> None:
    """Mark an agent as archived (hidden from list by default)."""
    # Don't archive unknown rooms silently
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
    """Permanently remove agent and its data (messages/events/tasks/settings)."""
    if room == "pm":
        # Safety: never delete the primary PM agent from helpers
        return
    cx = _get_conn()
    cx.execute("DELETE FROM messages WHERE room=?", (room,))
    cx.execute("DELETE FROM events WHERE room=?", (room,))
    cx.execute("DELETE FROM tasks WHERE room=?", (room,))
    cx.execute("DELETE FROM settings WHERE room=?", (room,))
    cx.execute("DELETE FROM agents WHERE room=?", (room,))
    cx.commit()


def recent_messages(room: str, limit: int = 50) -> List[sqlite3.Row]:
    cx = _get_conn()
    cur = cx.execute(
        (
            "SELECT ts, room, role, message, context FROM messages "
            "WHERE room=? ORDER BY id DESC LIMIT ?"
        ),
        (room, limit),
    )
    return list(reversed(cur.fetchall()))


def recent_events(room: str, limit: int = 50) -> List[sqlite3.Row]:
    cx = _get_conn()
    cur = cx.execute(
        (
            "SELECT ts, room, type, text FROM events "
            "WHERE room=? ORDER BY id DESC LIMIT ?"
        ),
        (room, limit),
    )
    return list(reversed(cur.fetchall()))


def message_count(room: str) -> int:
    cx = _get_conn()
    cur = cx.execute("SELECT COUNT(1) FROM messages WHERE room=?", (room,))
    return int(cur.fetchone()[0])


def messages_chunk(room: str, skip: int, limit: int = 20) -> List[sqlite3.Row]:
    cx = _get_conn()
    # select newest first with offset, then reverse for display order
    cur = cx.execute(
        (
            "SELECT id, ts, room, role, message, context FROM messages "
            "WHERE room=? ORDER BY id DESC LIMIT ? OFFSET ?"
        ),
        (room, limit, skip),
    )
    rows = cur.fetchall()
    return list(reversed(rows))


def clear_history(room: str) -> None:
    cx = _get_conn()
    cx.execute("DELETE FROM messages WHERE room=?", (room,))
    cx.execute("DELETE FROM events WHERE room=?", (room,))
    cx.commit()


def recent_timeline(room: str, limit: int = 100) -> List[sqlite3.Row]:
    cx = _get_conn()
    # Normalize into (ts, kind, role, type, text)
    cur = cx.execute(
        (
            "SELECT ts, 'msg' AS kind, role, NULL AS type, message AS text, context "
            "FROM messages WHERE room=? "
            "UNION ALL "
            "SELECT ts, 'evt' AS kind, NULL AS role, type, text, NULL AS context "
            "FROM events WHERE room=? "
            "ORDER BY ts ASC LIMIT ?"
        ),
        (room, room, limit),
    )
    return cur.fetchall()


def timeline_chunk(room: str, skip: int, limit: int = 50) -> List[sqlite3.Row]:
    cx = _get_conn()
    cur = cx.execute(
        (
            "SELECT ts, kind, role, type, text, context FROM ("
            "  SELECT ts, 'msg' AS kind, role, NULL AS type, message AS text, context "
            "  FROM messages WHERE room=? "
            "  UNION ALL "
            "  SELECT ts, 'evt' AS kind, NULL AS role, type, text, NULL AS context "
            "  FROM events WHERE room=? "
            ") ORDER BY ts DESC LIMIT ? OFFSET ?"
        ),
        (room, room, limit, skip),
    )
    rows = cur.fetchall()
    return list(reversed(rows))


def timeline_count(room: str) -> int:
    cx = _get_conn()
    cur = cx.execute(
        (
            "SELECT ("
            " (SELECT COUNT(1) FROM messages WHERE room=?) +"
            " (SELECT COUNT(1) FROM events WHERE room=?)"
            ")"
        ),
        (room, room),
    )
    return int(cur.fetchone()[0])


def set_setting(room: str, key: str, value: str) -> None:
    cx = _get_conn()
    cx.execute(
        "INSERT INTO settings(room,key,value) VALUES(?,?,?) "
        "ON CONFLICT(room,key) DO UPDATE SET value=excluded.value",
        (room, key, value),
    )
    cx.commit()


def get_settings(room: str) -> dict:
    cx = _get_conn()
    cur = cx.execute("SELECT key, value FROM settings WHERE room=?", (room,))
    out = {}
    for row in cur.fetchall():
        out[row["key"]] = row["value"]
    return out


def get_setting(room: str, key: str) -> Optional[str]:
    cx = _get_conn()
    cur = cx.execute("SELECT value FROM settings WHERE room=? AND key=?", (room, key))
    row = cur.fetchone()
    return row[0] if row else None


def get_agent(room: str) -> Optional[sqlite3.Row]:
    cx = _get_conn()
    cur = cx.execute(
        "SELECT room, kind, label, path FROM agents WHERE room=?",
        (room,),
    )
    return cur.fetchone()


def get_agent_by_label(label: str) -> Optional[sqlite3.Row]:
    """Return the first agent whose room or label matches case-insensitively."""

    lname = (label or "").strip().lower()
    if not lname:
        return None
    cx = _get_conn()
    cur = cx.execute(
        (
            "SELECT room, kind, label, path FROM agents "
            "WHERE LOWER(room)=? OR LOWER(COALESCE(label,''))=? LIMIT 1"
        ),
        (lname, lname),
    )
    return cur.fetchone()


def add_tasks(room: str, source_doc: str, items: List[dict]) -> None:
    cx = _get_conn()
    ts = now_iso()
    for i, it in enumerate(items, start=1):
        cx.execute(
            (
                "INSERT INTO tasks(room,source_doc,seq,title,detail,status,last_error,"
                "created_ts,updated_ts) VALUES(?,?,?,?,?,?,?, ?, ?)"
            ),
            (
                room,
                source_doc,
                i,
                it.get("title", f"Task {i}"),
                it.get("detail", it.get("title", "")),
                "todo",
                None,
                ts,
                ts,
            ),
        )
    cx.commit()


def add_tasks_with_meta(room: str, source_doc: str, items: List[dict]) -> None:
    """Insert tasks with optional multi-agent metadata.

    Each item may include: agent_label, target_room, target_path, block_seq,
    parent_path, depends_on (list), source_schema. Status defaults to 'todo'.
    """

    cx = _get_conn()
    ts = now_iso()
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
            (
                "INSERT INTO tasks(room,source_doc,seq,title,detail,status,last_error,"
                "retry_count,last_output,created_ts,updated_ts,agent_label,target_room,"
                "target_path,block_seq,parent_path,depends_on,source_schema) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)"
            ),
            (
                room,
                source_doc,
                seq_val,
                it.get("title", f"Task {i}"),
                it.get("detail", it.get("title", "")),
                it.get("status", "todo"),
                it.get("last_error"),
                it.get("retry_count", 0),
                it.get("last_output"),
                ts,
                ts,
                it.get("agent_label"),
                it.get("target_room"),
                it.get("target_path"),
                it.get("block_seq"),
                it.get("parent_path"),
                depends_val,
                it.get("source_schema"),
            ),
        )
    cx.commit()


def add_single_task(room: str, source_doc: str, title: str, detail: str) -> int:
    """Create a single TODO task and return its id.

    Seq is assigned as max(seq)+1 for the room.
    """
    cx = _get_conn()
    cur = cx.execute(
        "SELECT COALESCE(MAX(seq), 0) FROM tasks WHERE room=?",
        (room,),
    )
    next_seq = int(cur.fetchone()[0]) + 1
    ts = now_iso()
    cx.execute(
        (
            "INSERT INTO tasks(room, source_doc, seq, title, detail, status, "
            "last_error, retry_count, last_output, created_ts, updated_ts) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?)"
        ),
        (
            room,
            source_doc,
            next_seq,
            title,
            detail,
            "todo",
            None,
            0,
            None,
            ts,
            ts,
        ),
    )
    cur = cx.execute("SELECT last_insert_rowid()")
    task_id = int(cur.fetchone()[0])
    cx.commit()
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
    """Create a single task with metadata and return its id."""

    cx = _get_conn()
    cur = cx.execute(
        "SELECT COALESCE(MAX(seq), 0) FROM tasks WHERE room=?",
        (room,),
    )
    next_seq = int(cur.fetchone()[0]) + 1
    ts = now_iso()
    depends_val = None
    if depends_on:
        try:
            import json as _json

            depends_val = _json.dumps(depends_on)
        except Exception:
            depends_val = None
    cx.execute(
        (
            "INSERT INTO tasks(room, source_doc, seq, title, detail, status, "
            "last_error, retry_count, last_output, created_ts, updated_ts, "
            "agent_label, target_room, target_path, source_schema, depends_on) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)"
        ),
        (
            room,
            source_doc,
            next_seq,
            title,
            detail,
            status,
            None,
            0,
            None,
            ts,
            ts,
            agent_label,
            target_room,
            target_path,
            source_schema,
            depends_val,
        ),
    )
    cur = cx.execute("SELECT last_insert_rowid()")
    task_id = int(cur.fetchone()[0])
    cx.commit()
    return task_id


def list_tasks(room: str) -> List[sqlite3.Row]:
    cx = _get_conn()
    cur = cx.execute(
        (
            "SELECT id, room, source_doc, seq, title, detail, status, last_error, "
            "retry_count, last_output, agent_label, target_room, target_path, "
            "block_seq, parent_path, depends_on, source_schema "
            "FROM tasks WHERE room=? ORDER BY seq ASC"
        ),
        (room,),
    )
    return cur.fetchall()


def next_pending_task(room: str) -> Optional[sqlite3.Row]:
    cx = _get_conn()
    cur = cx.execute(
        (
            "SELECT id, title, detail FROM tasks WHERE room=? AND status IN "
            "('todo','retry') ORDER BY seq ASC LIMIT 1"
        ),
        (room,),
    )
    return cur.fetchone()


def set_task_status(task_id: int, status: str, err: Optional[str] = None) -> None:
    cx = _get_conn()
    ts = now_iso()
    cx.execute(
        "UPDATE tasks SET status=?, last_error=?, updated_ts=? WHERE id=?",
        (status, err, ts, task_id),
    )
    try:
        cur = cx.execute(
            "SELECT room, title FROM tasks WHERE id=?",
            (task_id,),
        )
        row = cur.fetchone()
        if row:
            room = row["room"]
            title = row["title"] or f"task:{task_id}"
            text = f"[task:{task_id}] {title} → {status}"
            cx.execute(
                "INSERT INTO events(ts, room, type, text) VALUES(?,?,?,?)",
                (ts, room, "status", text),
            )
    except Exception:
        # Best effort; do not block status writes on event logging.
        pass
    cx.commit()


def clear_tasks(room: str) -> None:
    cx = _get_conn()
    cx.execute("DELETE FROM tasks WHERE room=?", (room,))
    cx.commit()


def pending_count(room: str) -> int:
    cx = _get_conn()
    cur = cx.execute(
        (
            "SELECT COUNT(1) FROM tasks WHERE room=? AND status IN "
            "('todo','retry','in_progress')"
        ),
        (room,),
    )
    return int(cur.fetchone()[0])


def tasks_counts(room: str) -> dict:
    cx = _get_conn()
    cur = cx.execute(
        "SELECT status, COUNT(1) c FROM tasks WHERE room=? GROUP BY status",
        (room,),
    )
    out = {"todo": 0, "in_progress": 0, "retry": 0, "done": 0, "failed": 0}
    for row in cur.fetchall():
        out[row[0]] = int(row[1])
    return out


def failed_tasks(room: str, limit: int = 5, offset: int = 0) -> List[sqlite3.Row]:
    cx = _get_conn()
    cur = cx.execute(
        (
            "SELECT id, seq, title, status FROM tasks "
            "WHERE room=? AND status='failed' ORDER BY updated_ts DESC LIMIT ? OFFSET ?"
        ),
        (room, limit, offset),
    )
    return cur.fetchall()


def last_message(room: str) -> Optional[sqlite3.Row]:
    cx = _get_conn()
    cur = cx.execute(
        "SELECT id, role, message FROM messages WHERE room=? ORDER BY id DESC LIMIT 1",
        (room,),
    )
    return cur.fetchone()


def set_task_output(task_id: int, output: str) -> None:
    cx = _get_conn()
    cx.execute(
        "UPDATE tasks SET last_output=?, updated_ts=? WHERE id=?",
        (output, now_iso(), task_id),
    )
    cx.commit()


def get_task(task_id: int) -> Optional[sqlite3.Row]:
    cx = _get_conn()
    cur = cx.execute(
        (
            "SELECT id, room, title, detail, status, retry_count, last_error, "
            "last_output, agent_label, target_room, target_path, block_seq, "
            "parent_path, depends_on, source_schema FROM tasks WHERE id=?"
        ),
        (task_id,),
    )
    return cur.fetchone()


def inc_task_retry(task_id: int) -> int:
    cx = _get_conn()
    # increment and return value
    cx.execute(
        "UPDATE tasks SET retry_count = retry_count + 1, updated_ts=? WHERE id=?",
        (now_iso(), task_id),
    )
    cx.commit()
    cur = cx.execute("SELECT retry_count FROM tasks WHERE id=?", (task_id,))
    return int(cur.fetchone()[0])


def get_task_output(task_id: int) -> Optional[str]:
    cx = _get_conn()
    cur = cx.execute("SELECT last_output FROM tasks WHERE id=?", (task_id,))
    row = cur.fetchone()
    if not row:
        return None
    return row[0]
