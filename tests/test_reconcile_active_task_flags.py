import os
from pathlib import Path

from server import db as dbmod
from server.app import reconcile_active_task_flags
from server.task_registry import TaskState


class _StubRegistry:
    def __init__(self, state: TaskState, actor: str | None = None) -> None:
        self._state = state
        self._actor = actor

    def _record_for(self, task_id: str):
        class _Rec:
            def __init__(self, state: TaskState, actor: str | None) -> None:
                self.state = state
                self.last_update_actor = actor

        return _Rec(self._state, self._actor)


def test_reconcile_marks_done_and_clears_active(monkeypatch, tmp_path):
    # Point DBs at temp paths
    os.environ["DB_PATH"] = str(tmp_path / "ui.db")
    os.environ["TASK_REGISTRY_DB_PATH"] = str(tmp_path / "reg.db")
    dbmod.set_db_path(Path(os.environ["DB_PATH"]))
    dbmod.init_db()
    dbmod.ensure_default_agents()

    # Seed one in-progress task and active flags
    dbmod.add_tasks_with_meta(
        "pm",
        "spec",
        [{"title": "t1", "detail": "d1", "status": "in_progress"}],
    )
    dbmod.set_setting("pm", "pm_active", "1")
    dbmod.set_setting("pm", "pm_active_task", "1")

    # Registry says task:1 is DONE
    monkeypatch.setattr(
        "server.app.get_task_registry", lambda: _StubRegistry(TaskState.DONE)
    )

    updated = reconcile_active_task_flags()

    row = dbmod.get_task(1)
    assert row["status"] == "done"
    assert "1" in {str(tid) for tid in updated}
    assert dbmod.get_setting("pm", "pm_active") == "0"
    assert dbmod.get_setting("pm", "pm_active_task") == ""


def test_reconcile_requeues_ready_for_review(monkeypatch, tmp_path):
    # Point DBs at temp paths
    os.environ["DB_PATH"] = str(tmp_path / "ui.db")
    os.environ["TASK_REGISTRY_DB_PATH"] = str(tmp_path / "reg.db")
    dbmod.set_db_path(Path(os.environ["DB_PATH"]))
    dbmod.init_db()
    dbmod.ensure_default_agents()

    # Seed one in-progress task; PM is idle (pm_active defaults to 0)
    dbmod.add_tasks_with_meta(
        "pm",
        "spec",
        [{"title": "t1", "detail": "d1", "status": "in_progress"}],
    )

    # Registry reports READY_FOR_REVIEW from dev
    monkeypatch.setattr(
        "server.app.get_task_registry",
        lambda: _StubRegistry(TaskState.READY_FOR_REVIEW, actor="dev"),
    )

    updated = reconcile_active_task_flags()

    row = dbmod.get_task(1)
    assert row["status"] == "retry"
    assert "1" in {str(tid) for tid in updated}
    assert dbmod.get_setting("pm", "pm_active") == "0"
    assert dbmod.get_setting("pm", "pm_active_task") == ""
