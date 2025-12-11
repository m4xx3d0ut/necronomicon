from __future__ import annotations

import json
import os
import re
import threading
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

from sqlalchemy import (
    Column,
    ForeignKey,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    UniqueConstraint,
    create_engine,
    func,
    select,
    text,
    update,
)
from sqlalchemy.engine import Engine, Row

from .db_engine import get_task_registry_engine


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


metadata = MetaData()

task_entries = Table(
    "task_entries",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("task_id", String, nullable=False, unique=True),
    Column("title", Text),
    Column("detail", Text),
    Column("state", String, nullable=False),
    Column("assignee_room", String),
    Column("assignee_label", String),
    Column("spec_snippet", Text),
    Column("source_doc", Text),
    Column("ordinal", Integer),
    Column("metadata", Text),
    Column("created_ts", String, nullable=False),
    Column("updated_ts", String, nullable=False),
    Column("created_by", String),
    Column("last_update_summary", Text),
    Column("last_update_details", Text),
    Column("last_update_status", String),
    Column("last_update_actor", String),
    Column("last_update_ts", String),
)

task_updates = Table(
    "task_updates",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column(
        "task_id",
        String,
        ForeignKey("task_entries.task_id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("seq", Integer, nullable=False),
    Column("status", String, nullable=False),
    Column("summary", Text, nullable=False),
    Column("details", Text),
    Column("actor_room", String),
    Column("actor_kind", String),
    Column("evidence", Text),
    Column("created_ts", String, nullable=False),
    UniqueConstraint("task_id", "seq", name="uq_task_updates_task_seq"),
)


class TaskRegistry:
    """PostgreSQL/SQLite-backed registry for PM/DEV structured task state."""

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
        self._lock = threading.RLock()
        self._path = Path(path).resolve() if path else None
        self._engine = self._create_engine()
        metadata.create_all(self._engine)

    def _create_engine(self) -> Engine:
        # Explicit path forces sqlite; otherwise prefer env-provided URL
        if self._path is not None:
            url = f"sqlite:///{self._path}"
            return create_engine(
                url,
                echo=False,
                future=True,
                pool_pre_ping=True,
                connect_args={"check_same_thread": False},
            )
        if os.getenv("TASK_REGISTRY_DATABASE_URL"):
            return get_task_registry_engine()
        default_path = Path(
            os.getenv("TASK_REGISTRY_DB_PATH", "var/task_registry.db")
        ).resolve()
        default_path.parent.mkdir(parents=True, exist_ok=True)
        url = f"sqlite:///{default_path}"
        return create_engine(
            url,
            echo=False,
            future=True,
            pool_pre_ping=True,
            connect_args={"check_same_thread": False},
        )

    def close(self) -> None:
        try:
            self._engine.dispose()
        except Exception:
            pass

    def health(self) -> dict[str, str]:
        """Lightweight health probe that simply confirms DB accessibility."""
        try:
            with self._engine.connect() as cx:
                cx.execute(text("SELECT 1"))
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
        task_id = self._validate_task_id(task_id)
        with self._lock, self._engine.begin() as cx:
            ts = _utcnow()
            row = cx.execute(
                select(task_entries).where(task_entries.c.task_id == task_id)
            ).fetchone()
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
                cx.execute(task_entries.insert().values(**payload))
            else:
                data = row._mapping if hasattr(row, "_mapping") else row
                updates: dict[str, Any] = {}
                for column, value in (
                    ("title", title),
                    ("detail", detail),
                    ("spec_snippet", spec_snippet),
                    ("source_doc", source_doc),
                    ("ordinal", ordinal),
                ):
                    if value is not None and value != data[column]:
                        updates[column] = value
                if metadata:
                    merged = data["metadata"] or "{}"
                    existing = _loads(merged) or {}
                    if isinstance(existing, dict):
                        merged_meta = {**existing, **metadata}
                    else:
                        merged_meta = dict(metadata)
                    updates["metadata"] = _dumps(merged_meta)
                if updates:
                    updates["updated_ts"] = ts
                    cx.execute(
                        update(task_entries)
                        .where(task_entries.c.task_id == task_id)
                        .values(**updates)
                    )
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
        stmt = select(task_entries)
        if states:
            normalized = [TaskState.normalize(s) for s in states]
            stmt = stmt.where(task_entries.c.state.in_(normalized))
        if assignee_room:
            stmt = stmt.where(task_entries.c.assignee_room == assignee_room)
        stmt = stmt.order_by(text(order_by))
        if limit is not None:
            stmt = stmt.limit(int(limit))
        with self._lock, self._engine.connect() as cx:
            rows = cx.execute(stmt).fetchall()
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
        stmt = (
            select(task_updates)
            .where(task_updates.c.task_id.in_(task_ids))
            .order_by(task_updates.c.task_id, task_updates.c.seq.desc())
        )
        with self._lock, self._engine.connect() as cx:
            rows = cx.execute(stmt).fetchall()
        buckets: dict[str, list[TaskUpdate]] = {tid: [] for tid in task_ids}
        for row in rows:
            data = row._mapping if hasattr(row, "_mapping") else row
            tid = data["task_id"]
            bucket = buckets.setdefault(tid, [])
            if len(bucket) >= per_task_limit:
                continue
            bucket.append(self._row_to_update(row))
        for tid, items in buckets.items():
            items.reverse()
        return buckets

    # ----- internals ---------------------------------------------------

    def _record_for(self, task_id: str) -> TaskRecord:
        with self._lock, self._engine.connect() as cx:
            row = cx.execute(
                select(task_entries).where(task_entries.c.task_id == task_id)
            ).fetchone()
        if not row:
            raise TaskRegistryError(f"Unknown task '{task_id}'")
        return self._row_to_record(row)

    def _row_to_record(self, row: Row) -> TaskRecord:
        data = row._mapping if hasattr(row, "_mapping") else row
        metadata_val = _loads(data["metadata"]) or {}
        if not isinstance(metadata_val, dict):
            metadata_val = {}
        return TaskRecord(
            task_id=data["task_id"],
            title=data["title"],
            detail=data["detail"],
            state=data["state"],
            assignee_room=data["assignee_room"],
            assignee_label=data["assignee_label"],
            spec_snippet=data["spec_snippet"],
            source_doc=data["source_doc"],
            ordinal=data["ordinal"],
            metadata=metadata_val,
            created_ts=data["created_ts"],
            updated_ts=data["updated_ts"],
            created_by=data["created_by"],
            last_update_summary=data["last_update_summary"],
            last_update_details=data["last_update_details"],
            last_update_status=data["last_update_status"],
            last_update_actor=data["last_update_actor"],
            last_update_ts=data["last_update_ts"],
        )

    def _row_to_update(self, row: Row) -> TaskUpdate:
        data = row._mapping if hasattr(row, "_mapping") else row
        evidence_val = _loads(data["evidence"]) or []
        if not isinstance(evidence_val, list):
            evidence_val = []
        parsed: list[dict[str, Any]] = []
        for item in evidence_val:
            if isinstance(item, Mapping):
                parsed.append(
                    {"type": item.get("type"), "content": item.get("content")}
                )
        return TaskUpdate(
            id=data["id"],
            task_id=data["task_id"],
            seq=data["seq"],
            status=TaskState.normalize(data["status"]),
            summary=data["summary"],
            details=data["details"],
            actor_room=data["actor_room"],
            actor_kind=data["actor_kind"],
            evidence=parsed,
            created_ts=data["created_ts"],
        )

    def _next_seq(self, cx, task_id: str) -> int:
        cur = cx.execute(
            select(func.coalesce(func.max(task_updates.c.seq), 0)).where(
                task_updates.c.task_id == task_id
            )
        )
        return int(cur.scalar_one() or 0) + 1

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
        with self._lock, self._engine.begin() as cx:
            row = cx.execute(
                select(task_entries).where(task_entries.c.task_id == task_id)
            ).fetchone()
            if row is None:
                raise TaskRegistryError(f"Unknown task '{task_id}'")
            data = row._mapping if hasattr(row, "_mapping") else row
            new_state = TaskState.normalize(status)
            # Prevent non-PM actors from reopening tasks that are already DONE.
            if (
                data["state"] == TaskState.DONE
                and new_state != TaskState.DONE
                and actor_kind.lower() != "pm"
            ):
                raise TaskRegistryError(
                    "Cannot transition a completed task back to in_progress/blocked "
                    "unless the PM explicitly reopens it."
                )
            self._validate_transition(data["state"], new_state)
            seq = self._next_seq(cx, task_id)
            ts = _utcnow()
            evidence_text = _dumps(list(evidence)) if evidence else None
            cx.execute(
                task_updates.insert().values(
                    task_id=task_id,
                    seq=seq,
                    status=new_state,
                    summary=summary,
                    details=details,
                    actor_room=actor_room,
                    actor_kind=actor_kind,
                    evidence=evidence_text,
                    created_ts=ts,
                )
            )
            updates: dict[str, Any] = {
                "state": new_state,
                "updated_ts": ts,
                "last_update_summary": summary,
                "last_update_details": details,
                "last_update_status": new_state,
                "last_update_actor": actor_room,
                "last_update_ts": ts,
            }
            if assignee_room:
                updates["assignee_room"] = assignee_room
            if assignee_label is not None:
                updates["assignee_label"] = assignee_label
            cx.execute(
                update(task_entries)
                .where(task_entries.c.task_id == task_id)
                .values(**updates)
            )
        return self._record_for(task_id)


_DEFAULT_DB = Path(os.getenv("TASK_REGISTRY_DB_PATH", "var/task_registry.db")).resolve()
_REGISTRY_PATH = _DEFAULT_DB
_REGISTRY: TaskRegistry | None = None
_REGISTRY_LOCK = threading.Lock()


def configure_task_registry(path: str | Path) -> None:
    global _REGISTRY_PATH, _REGISTRY
    with _REGISTRY_LOCK:
        _REGISTRY_PATH = Path(path).resolve()
        _REGISTRY_PATH.parent.mkdir(parents=True, exist_ok=True)
        # Force sqlite override when a path is provided for tests.
        os.environ.pop("TASK_REGISTRY_DATABASE_URL", None)
        if _REGISTRY is not None:
            _REGISTRY.close()
            _REGISTRY = None


def get_task_registry() -> TaskRegistry:
    global _REGISTRY
    with _REGISTRY_LOCK:
        if _REGISTRY is None:
            # path override forces sqlite; otherwise env/database url
            path_override = (
                None if os.getenv("TASK_REGISTRY_DATABASE_URL") else _REGISTRY_PATH
            )
            _REGISTRY = TaskRegistry(path_override)
        return _REGISTRY


def reset_task_registry() -> None:
    global _REGISTRY
    with _REGISTRY_LOCK:
        if _REGISTRY is not None:
            _REGISTRY.close()
            _REGISTRY = None
