from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence


class TaskRegistryError(RuntimeError):
    """Raised when task state transitions or requests are invalid."""


class TaskState(str):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    BLOCKED = "blocked"
    READY_FOR_REVIEW = "ready_for_review"
    DONE = "done"
    FAILED = "failed"

    @classmethod
    def normalize(cls, raw: str) -> "TaskState":
        value = (raw or "").strip().lower()
        if value not in {
            cls.PENDING,
            cls.IN_PROGRESS,
            cls.BLOCKED,
            cls.READY_FOR_REVIEW,
            cls.DONE,
            cls.FAILED,
        }:
            raise TaskRegistryError(f"Unsupported task state '{raw}'.")
        return value  # type: ignore[return-value]


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def _loads(data: str | None) -> Any:
    if not data:
        return None
    try:
        return json.loads(data)
    except Exception:
        return None


def _dumps(data: Any) -> str | None:
    if data is None:
        return None
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


@dataclass
class TaskRecord:
    task_id: str
    title: str | None
    detail: str | None
    state: TaskState
    assignee_room: str | None
    assignee_label: str | None
    spec_snippet: str | None
    source_doc: str | None
    ordinal: int | None
    metadata: dict[str, Any]
    created_ts: str
    updated_ts: str
    created_by: str | None
    last_update_summary: str | None
    last_update_details: str | None
    last_update_status: str | None
    last_update_actor: str | None
    last_update_ts: str | None

    def to_dict(self, *, include_none: bool = False) -> dict[str, Any]:
        data = asdict(self)
        if not include_none:
            return {k: v for k, v in data.items() if v is not None or k == "metadata"}
        return data


@dataclass
class TaskUpdate:
    id: int
    task_id: str
    seq: int
    status: TaskState
    summary: str
    details: str | None
    actor_room: str | None
    actor_kind: str | None
    evidence: list[dict[str, Any]]
    created_ts: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


_DEFAULT_DB = Path(os.getenv("TASK_REGISTRY_DB_PATH", "var/task_registry.db")).resolve()
_DEFAULT_DB.parent.mkdir(parents=True, exist_ok=True)


class TaskRegistry:
    """SQLite-backed registry for PM/DEV structured task state."""

    _ALLOWED: Mapping[str, set[str]] = {
        TaskState.PENDING: {TaskState.IN_PROGRESS, TaskState.BLOCKED},
        TaskState.IN_PROGRESS: {
            TaskState.IN_PROGRESS,
            TaskState.BLOCKED,
            TaskState.READY_FOR_REVIEW,
            TaskState.DONE,
            TaskState.FAILED,
        },
        TaskState.BLOCKED: {
            TaskState.BLOCKED,
            TaskState.IN_PROGRESS,
            TaskState.READY_FOR_REVIEW,
            TaskState.FAILED,
        },
        TaskState.READY_FOR_REVIEW: {
            TaskState.READY_FOR_REVIEW,
            TaskState.DONE,
            TaskState.IN_PROGRESS,
            TaskState.BLOCKED,
            TaskState.FAILED,
        },
        TaskState.DONE: {TaskState.IN_PROGRESS, TaskState.DONE},
        TaskState.FAILED: {TaskState.IN_PROGRESS, TaskState.FAILED},
    }

    _TASK_ID_RE = re.compile(r"^task:[A-Za-z0-9][A-Za-z0-9._-]*$")

    def __init__(self, path: Path | str | None = None) -> None:
        self._path = Path(path or _DEFAULT_DB).resolve()
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self._path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._lock = threading.RLock()
        self._ensure_schema()

    def close(self) -> None:
        with self._lock:
            try:
                self._conn.close()
            except Exception:
                pass

    def health(self) -> dict[str, str]:
        """Lightweight health probe that simply confirms DB accessibility."""
        try:
            with self._lock:
                self._conn.execute("SELECT 1")
        except Exception as exc:
            raise TaskRegistryError(f"task registry db not accessible: {exc}")
        return {"status": "ok"}

    # ----- public API --------------------------------------------------

    @classmethod
    def _validate_task_id(cls, task_id: str) -> str:
        tid = (task_id or "").strip()
        if not tid:
            raise TaskRegistryError("task_id is required")
        if "task:task" in tid:
            raise TaskRegistryError("invalid task_id format: repeated 'task:'")
        if not cls._TASK_ID_RE.match(tid):
            raise TaskRegistryError("invalid task_id format; expected 'task:<id>'")
        return tid

    def create_or_update_task(
        self,
        task_id: str,
        *,
        title: str | None = None,
        detail: str | None = None,
        spec_snippet: str | None = None,
        source_doc: str | None = None,
        ordinal: int | None = None,
        created_by: str | None = None,
        metadata: Mapping[str, Any] | None = None,
    ) -> TaskRecord:
        """Ensure a task shell exists (status defaults to pending)."""

        task_id = self._validate_task_id(task_id)
        with self._lock:
            ts = _utcnow()
            row = self._fetch_task(task_id)
            if row is None:
                payload = {
                    "task_id": task_id,
                    "title": title,
                    "detail": detail,
                    "state": TaskState.PENDING,
                    "assignee_room": None,
                    "assignee_label": None,
                    "spec_snippet": spec_snippet,
                    "source_doc": source_doc,
                    "ordinal": ordinal,
                    "metadata": _dumps(metadata) or "{}",
                    "created_ts": ts,
                    "updated_ts": ts,
                    "created_by": created_by,
                }
                self._conn.execute(
                    (
                        "INSERT INTO task_entries("
                        + ",".join(payload.keys())
                        + ") VALUES("
                        + ",".join(["?"] * len(payload))
                        + ")"
                    ),
                    tuple(payload.values()),
                )
            else:
                updates: list[str] = []
                values: list[Any] = []
                for column, value in (
                    ("title", title),
                    ("detail", detail),
                    ("spec_snippet", spec_snippet),
                    ("source_doc", source_doc),
                    ("ordinal", ordinal),
                ):
                    if value is not None and value != row[column]:
                        updates.append(f"{column}=?")
                        values.append(value)
                if metadata:
                    merged = row["metadata"] or "{}"
                    existing = _loads(merged) or {}
                    if isinstance(existing, dict):
                        merged_meta = {**existing, **metadata}
                    else:
                        merged_meta = dict(metadata)
                    updates.append("metadata=?")
                    values.append(_dumps(merged_meta))
                if updates:
                    updates.append("updated_ts=?")
                    values.append(ts)
                    values.append(task_id)
                    self._conn.execute(
                        f"UPDATE task_entries SET {','.join(updates)} WHERE task_id=?",
                        tuple(values),
                    )
            self._conn.commit()
            return self._record_for(task_id)

    def assign_task(
        self,
        *,
        task_id: str,
        dev_room: str,
        summary: str,
        instructions: str,
        pm_room: str = "pm",
        assignee_label: str | None = None,
        title: str | None = None,
        detail: str | None = None,
        spec_snippet: str | None = None,
        source_doc: str | None = None,
        ordinal: int | None = None,
        metadata: Mapping[str, Any] | None = None,
    ) -> TaskRecord:
        if not dev_room:
            raise TaskRegistryError("dev_room is required")
        if not summary.strip():
            raise TaskRegistryError("summary is required")
        if not instructions.strip():
            raise TaskRegistryError("instructions are required")
        self.create_or_update_task(
            task_id,
            title=title,
            detail=detail,
            spec_snippet=spec_snippet,
            source_doc=source_doc,
            ordinal=ordinal,
            created_by=pm_room,
            metadata=metadata,
        )
        return self._insert_update(
            task_id,
            status=TaskState.IN_PROGRESS,
            summary=summary,
            details=instructions,
            actor_room=pm_room,
            actor_kind="pm",
            evidence=None,
            assignee_room=dev_room,
            assignee_label=assignee_label,
        )

    def record_update(
        self,
        *,
        task_id: str,
        status: str,
        summary: str,
        details: str | None,
        actor_room: str,
        actor_kind: str,
        evidence: Sequence[Mapping[str, Any]] | None = None,
    ) -> TaskRecord:
        task_id = self._validate_task_id(task_id)
        if not summary.strip():
            raise TaskRegistryError("summary is required")
        if not actor_room:
            raise TaskRegistryError("actor_room is required")
        if not actor_kind:
            raise TaskRegistryError("actor_kind is required")
        normalized = TaskState.normalize(status)
        ev_payload: list[dict[str, Any]] = []
        if evidence:
            for item in evidence:
                if not isinstance(item, Mapping):
                    continue
                etype = str(item.get("type") or "").strip()
                content = str(item.get("content") or "").strip()
                if etype and content:
                    ev_payload.append({"type": etype, "content": content})
        return self._insert_update(
            task_id,
            status=normalized,
            summary=summary,
            details=details,
            actor_room=actor_room,
            actor_kind=actor_kind,
            evidence=ev_payload or None,
        )

    def confirm_task(
        self,
        *,
        task_id: str,
        decision: str,
        notes: str | None,
        actor_room: str = "pm",
        actor_kind: str = "pm",
    ) -> TaskRecord:
        task_id = self._validate_task_id(task_id)
        normalized = (decision or "").strip().lower()
        if normalized not in {"accepted", "changes_requested"}:
            raise TaskRegistryError(
                "decision must be 'accepted' or 'changes_requested'"
            )
        status = TaskState.DONE if normalized == "accepted" else TaskState.IN_PROGRESS
        summary = "Task accepted" if status == TaskState.DONE else "Changes requested"
        details = notes or None
        return self._insert_update(
            task_id,
            status=status,
            summary=summary,
            details=details,
            actor_room=actor_room,
            actor_kind=actor_kind,
            evidence=None,
        )

    def list_tasks(
        self,
        *,
        states: Sequence[str] | None = None,
        assignee_room: str | None = None,
        limit: int | None = None,
        order_by: str = "updated_ts DESC",
    ) -> list[TaskRecord]:
        clauses: list[str] = []
        params: list[Any] = []
        if states:
            normalized = [TaskState.normalize(s) for s in states]
            placeholders = ",".join(["?"] * len(normalized))
            clauses.append(f"state IN ({placeholders})")
            params.extend(normalized)
        if assignee_room:
            clauses.append("assignee_room=?")
            params.append(assignee_room)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        limit_sql = ""
        if limit is not None:
            limit_sql = " LIMIT ?"
            params.append(int(limit))
        query = (
            "SELECT task_id,title,detail,state,assignee_room,assignee_label,"
            "spec_snippet,source_doc,ordinal,metadata,created_ts,updated_ts,"
            "created_by,last_update_summary,last_update_details,last_update_status,"
            "last_update_actor,last_update_ts FROM task_entries "
            + where
            + f" ORDER BY {order_by}"
            + limit_sql
        )
        with self._lock:
            cur = self._conn.execute(query, tuple(params))
            rows = cur.fetchall()
        return [self._row_to_record(row) for row in rows]

    def list_updates(
        self, task_id: str, *, limit: int | None = None
    ) -> list[TaskUpdate]:
        return self.list_updates_for_tasks([task_id], per_task_limit=limit or 50).get(
            task_id, []
        )

    def list_updates_for_tasks(
        self, task_ids: Sequence[str], *, per_task_limit: int = 3
    ) -> dict[str, list[TaskUpdate]]:
        if not task_ids:
            return {}
        placeholders = ",".join(["?"] * len(task_ids))
        query = (
            "SELECT id,task_id,seq,status,summary,details,actor_room,actor_kind,"
            "evidence,created_ts FROM task_updates WHERE task_id IN ("
            + placeholders
            + ") ORDER BY task_id, seq DESC"
        )
        with self._lock:
            cur = self._conn.execute(query, tuple(task_ids))
            rows = cur.fetchall()
        buckets: dict[str, list[TaskUpdate]] = {tid: [] for tid in task_ids}
        for row in rows:
            tid = row["task_id"]
            bucket = buckets.setdefault(tid, [])
            if len(bucket) >= per_task_limit:
                continue
            bucket.append(self._row_to_update(row))
        for tid, items in buckets.items():
            items.reverse()  # earliest-first for readability
        return buckets

    # ----- internals ---------------------------------------------------

    def _ensure_schema(self) -> None:
        with self._lock:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS task_entries (
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  task_id TEXT NOT NULL UNIQUE,
                  title TEXT,
                  detail TEXT,
                  state TEXT NOT NULL,
                  assignee_room TEXT,
                  assignee_label TEXT,
                  spec_snippet TEXT,
                  source_doc TEXT,
                  ordinal INTEGER,
                  metadata TEXT,
                  created_ts TEXT NOT NULL,
                  updated_ts TEXT NOT NULL,
                  created_by TEXT,
                  last_update_summary TEXT,
                  last_update_details TEXT,
                  last_update_status TEXT,
                  last_update_actor TEXT,
                  last_update_ts TEXT
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS task_updates (
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  task_id TEXT NOT NULL,
                  seq INTEGER NOT NULL,
                  status TEXT NOT NULL,
                  summary TEXT NOT NULL,
                  details TEXT,
                  actor_room TEXT,
                  actor_kind TEXT,
                  evidence TEXT,
                  created_ts TEXT NOT NULL,
                  UNIQUE(task_id, seq),
                  FOREIGN KEY(task_id)
                    REFERENCES task_entries(task_id)
                    ON DELETE CASCADE
                )
                """
            )
            self._conn.execute(
                (
                    "CREATE INDEX IF NOT EXISTS idx_task_updates_task "
                    "ON task_updates(task_id)"
                )
            )
            self._conn.commit()

    def _fetch_task(self, task_id: str) -> sqlite3.Row | None:
        cur = self._conn.execute(
            (
                "SELECT task_id,title,detail,state,assignee_room,assignee_label,"
                "spec_snippet,source_doc,ordinal,metadata,created_ts,updated_ts,"
                "created_by,last_update_summary,last_update_details,last_update_status,"
                "last_update_actor,last_update_ts FROM task_entries WHERE task_id=?"
            ),
            (task_id,),
        )
        return cur.fetchone()

    def _record_for(self, task_id: str) -> TaskRecord:
        with self._lock:
            row = self._fetch_task(task_id)
        if not row:
            raise TaskRegistryError(f"Unknown task '{task_id}'")
        return self._row_to_record(row)

    def _row_to_record(self, row: sqlite3.Row) -> TaskRecord:
        metadata = _loads(row["metadata"]) or {}
        if not isinstance(metadata, dict):
            metadata = {}
        return TaskRecord(
            task_id=row["task_id"],
            title=row["title"],
            detail=row["detail"],
            state=row["state"],
            assignee_room=row["assignee_room"],
            assignee_label=row["assignee_label"],
            spec_snippet=row["spec_snippet"],
            source_doc=row["source_doc"],
            ordinal=row["ordinal"],
            metadata=metadata,
            created_ts=row["created_ts"],
            updated_ts=row["updated_ts"],
            created_by=row["created_by"],
            last_update_summary=row["last_update_summary"],
            last_update_details=row["last_update_details"],
            last_update_status=row["last_update_status"],
            last_update_actor=row["last_update_actor"],
            last_update_ts=row["last_update_ts"],
        )

    def _row_to_update(self, row: sqlite3.Row) -> TaskUpdate:
        evidence = _loads(row["evidence"]) or []
        if not isinstance(evidence, list):
            evidence = []
        parsed: list[dict[str, Any]] = []
        for item in evidence:
            if isinstance(item, Mapping):
                parsed.append(
                    {"type": item.get("type"), "content": item.get("content")}
                )
        return TaskUpdate(
            id=row["id"],
            task_id=row["task_id"],
            seq=row["seq"],
            status=TaskState.normalize(row["status"]),
            summary=row["summary"],
            details=row["details"],
            actor_room=row["actor_room"],
            actor_kind=row["actor_kind"],
            evidence=parsed,
            created_ts=row["created_ts"],
        )

    def _next_seq(self, task_id: str) -> int:
        cur = self._conn.execute(
            "SELECT COALESCE(MAX(seq), 0) FROM task_updates WHERE task_id=?",
            (task_id,),
        )
        return int(cur.fetchone()[0]) + 1

    def _validate_transition(self, current: str, new: str) -> None:
        if current == new:
            return
        allowed = self._ALLOWED.get(current)
        if allowed is None:
            raise TaskRegistryError(f"Unknown current state '{current}'")
        if new not in allowed:
            raise TaskRegistryError(f"Cannot transition task from {current} to {new}")

    def _insert_update(
        self,
        task_id: str,
        *,
        status: str,
        summary: str,
        details: str | None,
        actor_room: str,
        actor_kind: str,
        evidence: Sequence[Mapping[str, Any]] | None,
        assignee_room: str | None = None,
        assignee_label: str | None = None,
    ) -> TaskRecord:
        with self._lock:
            row = self._fetch_task(task_id)
            if row is None:
                raise TaskRegistryError(f"Unknown task '{task_id}'")
            new_state = TaskState.normalize(status)
            self._validate_transition(row["state"], new_state)
            seq = self._next_seq(task_id)
            ts = _utcnow()
            payload = {
                "task_id": task_id,
                "seq": seq,
                "status": new_state,
                "summary": summary,
                "details": details,
                "actor_room": actor_room,
                "actor_kind": actor_kind,
                "evidence": _dumps(list(evidence)) if evidence else None,
                "created_ts": ts,
            }
            self._conn.execute(
                (
                    "INSERT INTO task_updates("
                    + ",".join(payload.keys())
                    + ") VALUES("
                    + ",".join(["?"] * len(payload))
                    + ")"
                ),
                tuple(payload.values()),
            )
            updates = [
                "state=?",
                "updated_ts=?",
                "last_update_summary=?",
                "last_update_details=?",
                "last_update_status=?",
                "last_update_actor=?",
                "last_update_ts=?",
            ]
            values: list[Any] = [
                new_state,
                ts,
                summary,
                details,
                new_state,
                actor_room,
                ts,
            ]
            if assignee_room:
                updates.append("assignee_room=?")
                values.append(assignee_room)
            if assignee_label is not None:
                updates.append("assignee_label=?")
                values.append(assignee_label)
            values.append(task_id)
            self._conn.execute(
                f"UPDATE task_entries SET {','.join(updates)} WHERE task_id=?",
                tuple(values),
            )
            self._conn.commit()
        return self._record_for(task_id)


_REGISTRY_PATH = _DEFAULT_DB
_REGISTRY: TaskRegistry | None = None
_REGISTRY_LOCK = threading.Lock()


def configure_task_registry(path: str | Path) -> None:
    global _REGISTRY_PATH, _REGISTRY
    with _REGISTRY_LOCK:
        _REGISTRY_PATH = Path(path).resolve()
        _REGISTRY_PATH.parent.mkdir(parents=True, exist_ok=True)
        if _REGISTRY is not None:
            _REGISTRY.close()
            _REGISTRY = None


def get_task_registry() -> TaskRegistry:
    global _REGISTRY
    with _REGISTRY_LOCK:
        if _REGISTRY is None:
            _REGISTRY = TaskRegistry(_REGISTRY_PATH)
        return _REGISTRY


def reset_task_registry() -> None:
    global _REGISTRY
    with _REGISTRY_LOCK:
        if _REGISTRY is not None:
            _REGISTRY.close()
            _REGISTRY = None
