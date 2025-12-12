import uuid

import httpx
import pytest
from starlette.testclient import TestClient

from server import db as dbmod
from server import pm_orchestrator
from server import task_registry as tr
from server.pm_orchestrator import SCHEMA_MULTI, dispatch_ready_tasks
from server.task_registry import TaskRegistryError, TaskState
from server.workspaces import ensure_pm_workspace


@pytest.fixture(autouse=True)
def _task_registry_tmp(tmp_path):
    db_path = tmp_path / "task-registry.sqlite3"
    tr.configure_task_registry(db_path)
    yield
    tr.reset_task_registry()


@pytest.fixture(autouse=True)
def _tmp_db(tmp_path):
    db_path = tmp_path / "data.sqlite3"
    dbmod.set_db_path(db_path)
    dbmod.init_db()
    yield


@pytest.fixture(autouse=True)
def _force_mcp_ready(monkeypatch):
    async def _ready(*args, **kwargs):  # type: ignore[override]
        return True

    monkeypatch.setattr(pm_orchestrator, "_ensure_task_registry_mcp_ready", _ready)


def test_registry_state_transitions():
    registry = tr.get_task_registry()
    registry.create_or_update_task("task:demo", title="Demo", detail="check flow")
    record = registry.assign_task(
        task_id="task:demo",
        dev_room="dev-smoke",
        summary="Start work",
        instructions="echo hello",
        assignee_label="smoke",
    )
    assert record.state == "in_progress"
    record = registry.record_update(
        task_id="task:demo",
        status="blocked",
        summary="Need credentials",
        details="OPENAI_API_KEY missing",
        actor_room="dev-smoke",
        actor_kind="dev",
    )
    assert record.state == "blocked"
    record = registry.record_update(
        task_id="task:demo",
        status="in_progress",
        summary="Unblocked",
        details="ENV set",
        actor_room="dev-smoke",
        actor_kind="dev",
    )
    record = registry.record_update(
        task_id="task:demo",
        status="ready_for_review",
        summary="Patch ready",
        details="tests pass",
        actor_room="dev-smoke",
        actor_kind="dev",
    )
    assert record.state == "ready_for_review"
    record = registry.confirm_task(
        task_id="task:demo",
        decision="accepted",
        notes="LGTM",
    )
    assert record.state == "done"
    history = registry.list_updates("task:demo")
    assert len(history) == 5  # assign + blocked + resume + RFR + accept


def test_invalid_transition_rejected():
    registry = tr.get_task_registry()
    registry.create_or_update_task("task:oob")
    with pytest.raises(TaskRegistryError):
        registry.record_update(
            task_id="task:oob",
            status="ready_for_review",
            summary="skipping",
            details=None,
            actor_room="dev-oob",
            actor_kind="dev",
        )


def test_task_registry_api_flow(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    dev_room = dbmod.add_agent(kind="dev", label="Task Dev", path=str(repo))
    from server.app import app

    task_id = f"task:{uuid.uuid4().hex[:6]}"
    with TestClient(app) as client:
        resp = client.post(
            "/api/task_registry/pm.assign_task",
            json={
                "task_id": task_id,
                "dev_agent_id": dev_room,
                "instructions": (
                    "Goal: create placeholder file.\n"
                    "Steps: touch foo && echo hello > foo\n"
                    "Acceptance: foo exists with content."
                ),
                "summary": "Create foo",
                "title": "Foo",
                "metadata": {"workspace_path": "review/demo"},
            },
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()["task"]
        assert data["state"] == "in_progress"

        resp = client.post(
            "/api/task_registry/dev.task_update",
            json={
                "task_id": task_id,
                "status": "blocked",
                "summary": "Missing secrets",
                "details": "Need credentials",
                "actor_room": dev_room,
            },
        )
        assert resp.status_code == 200
        data = resp.json()["task"]
        assert data["state"] == "blocked"

        resp = client.post(
            "/api/task_registry/dev.task_update",
            json={
                "task_id": task_id,
                "status": "in_progress",
                "summary": "Unblocked",
                "details": "Secrets added",
                "actor_room": dev_room,
            },
        )
        assert resp.status_code == 200

        resp = client.post(
            "/api/task_registry/dev.task_update",
            json={
                "task_id": task_id,
                "status": "ready_for_review",
                "summary": "Patch ready",
                "details": "tests pass",
                "actor_room": dev_room,
            },
        )
        assert resp.status_code == 200
        data = resp.json()["task"]
        assert data["state"] == "ready_for_review"

        resp = client.post(
            "/api/task_registry/pm.confirm_task",
            json={
                "task_id": task_id,
                "decision": "accepted",
            },
        )
        assert resp.status_code == 200
        data = resp.json()["task"]
        assert data["state"] == "done"

        resp = client.get("/api/task_registry/tasks?states=done&history=2")
        assert resp.status_code == 200
        payload = resp.json()["tasks"]
        resp = client.post(
            "/api/task_registry/task.get_state",
            json={"task_id": task_id, "history_limit": 2},
        )
        assert resp.status_code == 200
        state_payload = resp.json()["task"]
        assert state_payload["task_id"] == task_id
        assert len(state_payload.get("history", [])) <= 2

        resp = client.post(
            "/api/task_registry/pm.list_tasks_for_dev",
            json={"dev_room": dev_room, "states": ["done"], "history_limit": 1},
        )
        assert resp.status_code == 200
        listed = resp.json()["tasks"]
        assert any(t["task_id"] == task_id for t in listed)
    assert any(t["task_id"] == task_id for t in payload)


@pytest.mark.anyio("asyncio")
async def test_auto_verify_accepts_when_checks_pass(tmp_path, monkeypatch):
    from server.app import app

    monkeypatch.setenv("PM_WORKDIRS", str(tmp_path / "pm-ws"))

    dev_repo = tmp_path / "devrepo"
    dev_repo.mkdir()
    (dev_repo / "README.md").write_text(
        "hello Run Spec agent fixture\n", encoding="utf-8"
    )
    (dev_repo / "tasks").mkdir()
    (dev_repo / "tasks" / "todo.md").write_text("[ ] item\n", encoding="utf-8")
    dev_room = dbmod.add_agent(kind="dev", label="DEV", path=str(dev_repo))

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as ac:
        task_id = f"task:{uuid.uuid4().hex[:6]}"
        resp = await ac.post(
            "/api/task_registry/pm.assign_task",
            json={
                "task_id": task_id,
                "dev_agent_id": dev_room,
                "instructions": (
                    "Goal: finish doc.\nSteps: copy files.\nAcceptance: checks pass."
                ),
                "summary": "auto verify",
                "metadata": {
                    "workspace_path": f"review/{task_id}",
                    "checks": [
                        {
                            "type": "file_contains",
                            "path": "README.md",
                            "pattern": "Run Spec agent fixture",
                        },
                        {
                            "type": "todo_unchecked_exact",
                            "path": "tasks/todo.md",
                            "count": 1,
                        },
                    ],
                },
            },
        )
        assert resp.status_code == 200

        record_before = tr.get_task_registry()._record_for(task_id)  # type: ignore[attr-defined]
        assert "checks" in (record_before.metadata or {})

        resp = await ac.post(
            "/api/task_registry/dev.task_update",
            json={
                "task_id": task_id,
                "status": "ready_for_review",
                "summary": "done",
                "actor_room": dev_room,
            },
        )
        assert resp.status_code == 200
        # run auto-verify directly (background is best-effort)
        from server.app import _auto_verify_task_sync

        record = await _auto_verify_task_sync({"task_id": task_id})
        assert record.state == "done"
        resp = await ac.post(
            "/api/task_registry/task.get_state",
            json={"task_id": task_id, "history_limit": 5},
        )
        assert resp.status_code == 200
        data = resp.json()["task"]
        assert data["state"] == "done"
        history = data.get("history", [])
        assert any(h["status"] == "done" for h in history)


@pytest.mark.anyio("asyncio")
async def test_followup_auto_verify_rechecks_parent(tmp_path, monkeypatch):
    from server.app import _auto_verify_task_sync, _spawn_followup_dev_task

    monkeypatch.setenv("PM_WORKDIRS", str(tmp_path / "pm-root"))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "pm-root"))

    dev_repo = tmp_path / "dev-followup"
    dev_repo.mkdir()
    (dev_repo / "README.md").write_text(
        "Run Spec agent fixture documentation\n", encoding="utf-8"
    )
    (dev_repo / "tasks").mkdir()
    (dev_repo / "tasks" / "todo.md").write_text("[ ] item\n", encoding="utf-8")
    dev_room = dbmod.add_agent(kind="dev", label="DEV", path=str(dev_repo))

    registry = tr.get_task_registry()
    parent_task_id = "task:parent"
    meta = {
        "workspace_path": f"review/{parent_task_id}",
        "checks": [
            {
                "type": "file_contains",
                "path": "README.md",
                "pattern": "Run Spec agent fixture",
            },
            {
                "type": "todo_unchecked_exact",
                "path": "tasks/todo.md",
                "count": 1,
            },
        ],
    }
    registry.create_or_update_task(
        parent_task_id,
        title="Parent integ",
        detail="check files",
        metadata=meta,
    )
    registry.assign_task(
        task_id=parent_task_id,
        dev_room=dev_room,
        summary="Parent integ",
        instructions="check files",
        pm_room="pm",
        metadata=meta,
    )
    parent_record = registry.confirm_task(
        task_id=parent_task_id,
        decision="changes_requested",
        notes="Fix checks",
    )
    followup_id = await _spawn_followup_dev_task(
        parent_task_id, parent_record, "Fix checks"
    )
    assert followup_id

    registry.record_update(
        task_id=followup_id,
        status=TaskState.READY_FOR_REVIEW,
        summary="ready",
        details=None,
        actor_room=dev_room,
        actor_kind="dev",
    )

    child_record = await _auto_verify_task_sync({"task_id": followup_id})
    assert child_record.state == TaskState.DONE
    parent_after = registry._record_for(parent_task_id)  # type: ignore[attr-defined]
    assert parent_after.state == TaskState.DONE


def test_pm_assign_rejects_vague_instructions(tmp_path):
    repo = tmp_path / "repo-short"
    repo.mkdir()
    dev_room = dbmod.add_agent(kind="dev", label="Short", path=str(repo))
    from server.app import app

    task_id = f"task:{uuid.uuid4().hex[:6]}"
    with TestClient(app) as client:
        resp = client.post(
            "/api/task_registry/pm.assign_task",
            json={
                "task_id": task_id,
                "dev_agent_id": dev_room,
                "instructions": "do it",
                "summary": "too short",
                "metadata": {"workspace_path": "review/short"},
            },
        )
        assert resp.status_code == 422
        assert "instructions too short" in resp.json()["error"]


def test_blocked_missing_requirements_sets_metadata(tmp_path):
    repo = tmp_path / "repo-missing"
    repo.mkdir()
    dev_room = dbmod.add_agent(kind="dev", label="Needs", path=str(repo))
    from server.app import app

    task_id = f"task:{uuid.uuid4().hex[:6]}"
    with TestClient(app) as client:
        resp = client.post(
            "/api/task_registry/pm.assign_task",
            json={
                "task_id": task_id,
                "dev_agent_id": dev_room,
                "instructions": (
                    "Goal: investigate\n"
                    "Steps: read logs\n"
                    "Acceptance: summarize findings."
                ),
                "summary": "Investigate logs",
                "metadata": {"workspace_path": "review/missing"},
            },
        )
        assert resp.status_code == 200

        resp = client.post(
            "/api/task_registry/dev.task_update",
            json={
                "task_id": task_id,
                "status": "blocked",
                "summary": (
                    "No concrete task requirements were provided in the repo or "
                    "task registry, so I need clarification before proceeding."
                ),
                "actor_room": dev_room,
            },
        )
        assert resp.status_code == 200

    record = tr.get_task_registry()._record_for(task_id)  # type: ignore[attr-defined]
    assert record.metadata.get("needs_instructions") is True


@pytest.mark.anyio("asyncio")
async def test_flag_missing_requirements_notifies(monkeypatch):
    from server import app as appmod

    calls: list[tuple[str, str]] = []

    async def fake_notify(room, msg):
        calls.append((room, msg))

    monkeypatch.setattr(appmod, "_notify_room", fake_notify)

    class DummyRegistry:
        def __init__(self):
            self.meta = None

        def create_or_update_task(self, task_id, metadata=None, **_kwargs):
            self.meta = metadata

    dummy_reg = DummyRegistry()
    monkeypatch.setattr(appmod, "get_task_registry", lambda: dummy_reg)
    monkeypatch.setattr(dbmod, "set_setting", lambda *_, **__: None)

    record = type("Rec", (), {"metadata": {}, "assignee_room": "dev99"})
    await appmod._flag_missing_requirements(
        "task:test", summary="missing", details=None, record=record
    )
    assert dummy_reg.meta and dummy_reg.meta.get("needs_instructions") is True
    assert any(room == "pm" for room, _msg in calls)
    assert any(room == "dev99" for room, _msg in calls)


def test_ui_task_status_confirms_registry(tmp_path):
    registry = tr.get_task_registry()
    dbmod.clear_tasks("pm")
    dbmod.add_tasks_with_meta(
        "pm",
        source_doc="spec",
        items=[{"title": "UI Task", "detail": "Do it"}],
    )
    task_row = dbmod.list_tasks("pm")[0]
    tid = int(task_row["id"])
    registry.create_or_update_task(f"task:{tid}", title="UI Task", detail="Do it")
    registry.assign_task(
        task_id=f"task:{tid}",
        dev_room="dev",
        summary="UI Task",
        instructions="Do it",
        pm_room="pm",
    )
    from server.app import app

    with TestClient(app) as client:
        resp = client.post("/ui/task/status", data={"task_id": tid, "action": "done"})
        assert resp.status_code == 204

    records = tr.get_task_registry().list_tasks()
    record = next(r for r in records if r.task_id == f"task:{tid}")
    assert record.state == "done"


def test_legacy_done_helper_marks_ready_and_done():
    registry = tr.get_task_registry()
    registry.create_or_update_task("task:42", title="Legacy", detail="demo")
    registry.assign_task(
        task_id="task:42",
        dev_room="dev",
        summary="Legacy",
        instructions="demo",
        pm_room="pm",
    )
    from server.app import _registry_handle_legacy_done

    _registry_handle_legacy_done(42, "[task:42] done")
    records = registry.list_tasks()
    record = next(r for r in records if r.task_id == "task:42")
    assert record.state == "done"
    statuses = [update.status for update in registry.list_updates("task:42")]
    assert "ready_for_review" in statuses
    assert statuses[-1] == "done"


def test_task_registry_health_endpoint():
    from server.app import app

    with TestClient(app) as client:
        resp = client.post("/api/task_registry/mcp.health", json={})
        assert resp.status_code == 200
        assert resp.json()["status"] == "ok"


@pytest.mark.anyio("asyncio")
async def test_dispatch_waits_for_mcp(monkeypatch):
    async def _not_ready(*args, **kwargs):  # type: ignore[override]
        return False

    monkeypatch.setattr(pm_orchestrator, "_ensure_task_registry_mcp_ready", _not_ready)
    dbmod.clear_tasks("pm")
    dbmod.add_tasks_with_meta(
        "pm",
        source_doc="spec",
        items=[{"title": "Dispatch", "detail": "work", "target_room": "dev"}],
    )
    dbmod.set_setting("pm", "pm_run_schema", SCHEMA_MULTI)

    events: list[tuple[str, str, str]] = []

    async def fake_enqueue(room, message, role="user", context=None):
        events.append((room, message, role))

    dispatched = await dispatch_ready_tasks(fake_enqueue, "pm")
    assert dispatched == []
    assert not events


@pytest.mark.anyio("asyncio")
async def test_dispatch_updates_registry_state():
    registry = tr.get_task_registry()
    dbmod.clear_tasks("pm")
    dbmod.add_tasks_with_meta(
        "pm",
        source_doc="spec",
        items=[{"title": "Dispatch", "detail": "work", "target_room": "dev"}],
    )
    task_row = dbmod.list_tasks("pm")[0]
    tid = int(task_row["id"])

    events = []

    async def fake_enqueue(room, message, role="user", context=None):
        events.append((room, message, role))

    await dispatch_ready_tasks(fake_enqueue, "pm")
    assert events, "dispatch should emit instructions"
    records = registry.list_tasks()
    record = next(r for r in records if r.task_id == f"task:{tid}")
    assert record.state == "in_progress"


@pytest.mark.anyio("asyncio")
async def test_dev_publish_artifacts_endpoint(tmp_path, monkeypatch):
    db_path = tmp_path / "data.db"
    dbmod.set_db_path(db_path)
    dbmod.init_db()
    monkeypatch.setenv("PM_WORKDIRS", str(tmp_path / "pm-root"))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "pm-root"))
    dbmod.ensure_default_agents()

    dev_path = tmp_path / "devrepo"
    dev_path.mkdir()
    (dev_path / "notes.txt").write_text("hello", encoding="utf-8")
    dbmod.add_agent(kind="dev", room="devpub", label="DEV", path=str(dev_path))

    from server.app import app

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as ac:
        resp = await ac.post(
            "/api/task_registry/dev.publish_artifacts",
            json={
                "task_id": "task:test",
                "paths": ["notes.txt"],
                "dev_room": "devpub",
                "overwrite": True,
            },
        )
    assert resp.status_code == 200
    data = resp.json()
    assert data["copied"] == 1

    ensure_pm_workspace("pm", "PM Agent")
    copied = tmp_path / "pm-root" / "default" / "review" / "task:test" / "notes.txt"
    assert copied.read_text(encoding="utf-8") == "hello"
