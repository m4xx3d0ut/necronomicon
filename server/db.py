from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

DB_PATH = Path(os.getenv("DB_PATH", "var/data.db"))
DB_PATH.parent.mkdir(parents=True, exist_ok=True)

_conn: Optional[sqlite3.Connection] = None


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
          message TEXT NOT NULL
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
    cx.commit()


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def add_message(room: str, role: str, message: str) -> None:
    cx = _get_conn()
    cx.execute(
        "INSERT INTO messages(ts, room, role, message) VALUES(?,?,?,?)",
        (now_iso(), room, role, message),
    )
    cx.commit()


def add_event(room: str, type_: str, text: Optional[str]) -> None:
    cx = _get_conn()
    cx.execute(
        "INSERT INTO events(ts, room, type, text) VALUES(?,?,?,?)",
        (now_iso(), room, type_, text),
    )
    cx.commit()


def recent_messages(room: str, limit: int = 50) -> List[sqlite3.Row]:
    cx = _get_conn()
    cur = cx.execute(
        (
            "SELECT ts, room, role, message FROM messages "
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
            "SELECT id, ts, room, role, message FROM messages "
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
            "SELECT ts, 'msg' AS kind, role, NULL AS type, message AS text "
            "FROM messages WHERE room=? "
            "UNION ALL "
            "SELECT ts, 'evt' AS kind, NULL AS role, type, text "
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
            "SELECT ts, kind, role, type, text FROM ("
            "  SELECT ts, 'msg' AS kind, role, NULL AS type, message AS text "
            "  FROM messages WHERE room=? "
            "  UNION ALL "
            "  SELECT ts, 'evt' AS kind, NULL AS role, type, text "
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


def get_setting(room: str, key: str) -> Optional[str]:
    cx = _get_conn()
    cur = cx.execute("SELECT value FROM settings WHERE room=? AND key=?", (room, key))
    row = cur.fetchone()
    return row[0] if row else None
