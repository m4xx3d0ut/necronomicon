import os
import tempfile

import pytest

from server.task_registry import TaskRegistry, TaskRegistryError, TaskState


def test_blocked_can_move_to_ready_for_review():
    tmp = tempfile.NamedTemporaryFile(delete=False)
    path = tmp.name
    tmp.close()
    try:
        reg = TaskRegistry(path)
        reg.create_or_update_task(
            "task:99",
            title="t",
            detail="d",
            spec_snippet=None,
            source_doc=None,
            ordinal=None,
            created_by="pm",
            metadata=None,
        )
        reg.record_update(
            task_id="task:99",
            status=TaskState.BLOCKED,
            summary="blocked",
            details=None,
            actor_room="pm",
            actor_kind="pm",
        )
        reg.record_update(
            task_id="task:99",
            status=TaskState.READY_FOR_REVIEW,
            summary="unblocked",
            details=None,
            actor_room="dev",
            actor_kind="dev",
        )
        rec = reg._record_for("task:99")  # type: ignore[attr-defined]
        assert rec.state == TaskState.READY_FOR_REVIEW
    finally:
        try:
            reg.close()
        except Exception:
            pass
        os.unlink(path)


def test_invalid_transition_raises():
    tmp = tempfile.NamedTemporaryFile(delete=False)
    path = tmp.name
    tmp.close()
    try:
        reg = TaskRegistry(path)
        reg.create_or_update_task(
            "task:100",
            title="t",
            detail="d",
            spec_snippet=None,
            source_doc=None,
            ordinal=None,
            created_by="pm",
            metadata=None,
        )
        with pytest.raises(TaskRegistryError):
            reg.record_update(
                task_id="task:100",
                status="done",
                summary="bad",
                details=None,
                actor_room="pm",
                actor_kind="pm",
            )
    finally:
        try:
            reg.close()
        except Exception:
            pass
        os.unlink(path)
