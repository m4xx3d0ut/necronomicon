import json
import os
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from starlette.requests import Request


@pytest.mark.anyio("asyncio")
async def test_start_dispatch_and_summary(monkeypatch):
    # Ensure OpenAI path is not used
    if os.environ.get("OPENAI_API_KEY"):
        monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    from server import db as dbmod
    from server.pm_orchestrator import (
        dispatch_task_by_id,
        final_summary,
        next_and_dispatch,
        start_from_markdown,
    )

    # Fresh DB state for room 'pm'
    dbmod.init_db()
    dbmod.clear_tasks("pm")

    # Seed tasks from markdown headings (fallback extractor)
    md = """
    # Alpha
    Some text
    ## Beta
    ### Gamma
    """.strip()

    await start_from_markdown("pm", "spec.md", md)
    tasks = dbmod.list_tasks("pm")
    assert len(tasks) >= 3
    assert tasks[0]["status"] == "todo"

    # Capture enqueued messages
    sent = []

    async def enqueue(room, msg, role="pm-agent"):
        sent.append((room, msg, role))

    # Dispatch the first pending task
    tid = await next_and_dispatch(enqueue, "pm")
    assert isinstance(tid, int)
    # Two messages should be sent: instruction + reminder
    assert len(sent) == 2
    assert sent[0][0] == "dev" and f"[task:{tid}]" in sent[0][1]
    # Mark it done to exercise summary path later
    dbmod.set_task_status(tid, "done")

    # Dispatch by id (explicit)
    sent.clear()
    await dispatch_task_by_id(enqueue, "pm", tid)
    assert len(sent) == 2
    assert sent[0][0] == "dev" and f"[task:{tid}]" in sent[0][1]

    # Final summary with no API key falls back to PM summary string
    sent.clear()
    await final_summary(enqueue, "pm")
    assert any(m[0] == "pm" and m[1].startswith("PM summary:") for m in sent)


@pytest.mark.anyio("asyncio")
async def test_extract_tasks_from_markdown_openai(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    from server.pm_orchestrator import extract_tasks_from_markdown

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {"tasks": [{"title": "Delta", "detail": "Finish"}]}
                            )
                        }
                    }
                ]
            }

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url, headers=None, json=None):
            return FakeResponse()

    monkeypatch.setattr("server.pm_orchestrator.httpx.AsyncClient", FakeClient)

    tasks, schema = await extract_tasks_from_markdown("Spec text")
    assert schema == "legacy"
    assert tasks == [{"title": "Delta", "detail": "Finish"}]


@pytest.mark.anyio("asyncio")
async def test_final_summary_with_openai(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    from server import db as dbmod
    from server.pm_orchestrator import final_summary

    dbmod.init_db()
    room = f"pm_cov_{uuid.uuid4().hex[:6]}"
    dbmod.clear_tasks(room)
    dbmod.add_tasks(
        room,
        "spec.md",
        [
            {"title": "Alpha", "detail": "Do alpha"},
            {"title": "Beta", "detail": "Do beta"},
        ],
    )
    tasks = dbmod.list_tasks(room)
    dbmod.set_task_status(tasks[0]["id"], "done")

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {"choices": [{"message": {"content": "AI summary"}}]}

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url, headers=None, json=None):
            return FakeResponse()

    monkeypatch.setattr("server.pm_orchestrator.httpx.AsyncClient", FakeClient)

    sent = []

    async def enqueue(room_name, msg, role="pm-agent"):
        sent.append((room_name, msg, role))

    recorded = {}

    async def fake_webhook(payload):
        recorded["payload"] = payload

    monkeypatch.setattr("server.pm_orchestrator._webhook_notify", fake_webhook)

    await final_summary(enqueue, room)
    assert any(m[1] == "AI summary" for m in sent)
    assert recorded["payload"]["done"] == 1


@pytest.mark.anyio("asyncio")
async def test_webhook_notify_posts(monkeypatch):
    monkeypatch.setenv("WEBHOOK_URL", "https://example.com/hook")
    from server.pm_orchestrator import _webhook_notify

    recorded = {}

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url, json=None):
            recorded["url"] = url
            recorded["payload"] = json

    monkeypatch.setattr("server.pm_orchestrator.httpx.AsyncClient", FakeClient)

    await _webhook_notify({"hello": "world"})
    assert recorded["url"].endswith("/hook")
    assert recorded["payload"]["hello"] == "world"


def test_mount_repo_creates_missing_repo(monkeypatch, tmp_path):
    monkeypatch.setenv("PM_WORKDIRS", str(tmp_path / "pmw"))
    repo_dir = tmp_path / "missing-repo"
    assert not repo_dir.exists()

    from server.pm_orchestrator import _mount_repo_for_pm

    mounted = Path(_mount_repo_for_pm(str(repo_dir)))

    assert repo_dir.exists()
    assert (repo_dir / ".git").exists()
    assert mounted.exists()
    assert mounted.resolve() == repo_dir.resolve()


@pytest.mark.anyio("asyncio")
async def test_cancel_stream_for_room(monkeypatch, tmp_path):
    from server import app as appmod
    from server import db as dbmod

    dbmod.init_db()
    dbmod.clear_tasks("pm")
    appmod._CANCEL_FLAGS.clear()
    appmod._ACTIVE_STREAMS.clear()

    dbmod.add_agent(
        kind="dev",
        room="devx",
        label="DEVX",
        path=str(tmp_path),
    )
    dbmod.set_setting("devx", "provider", "codex-local")
    dbmod.set_setting("devx", "codex_local_thread_id", "thread-abc")

    calls: list[str] = []

    class DummyClient:
        async def cancel_thread(self, thread_id, request_id=None):
            calls.append(thread_id)

    monkeypatch.setattr("server.app.get_codex_local_client", lambda: DummyClient())

    ev = appmod._cancel_event_for("devx")
    assert not ev.is_set()

    await appmod._cancel_stream_for_room("devx")

    assert ev.is_set()
    assert calls == ["thread-abc"]


@pytest.mark.anyio("asyncio")
async def test_cancel_stream_falls_back_to_active_ids(monkeypatch, tmp_path):
    from server import app as appmod
    from server import db as dbmod

    dbmod.init_db()
    dbmod.clear_tasks("pm")
    appmod._CANCEL_FLAGS.clear()
    appmod._ACTIVE_STREAMS.clear()

    dbmod.add_agent(
        kind="dev",
        room="devy",
        label="DEVY",
        path=str(tmp_path),
    )
    dbmod.set_setting("devy", "provider", "codex-local")
    # No thread/request id saved yet; rely on active tracker
    appmod._track_active_stream("devy", request_id="req-123")

    calls: list[tuple[str | None, str | None]] = []

    class DummyClient:
        async def cancel_thread(self, thread_id=None, request_id=None):
            calls.append((thread_id, request_id))

    monkeypatch.setattr("server.app.get_codex_local_client", lambda: DummyClient())

    ev = appmod._cancel_event_for("devy")
    assert not ev.is_set()

    await appmod._cancel_stream_for_room("devy")

    assert ev.is_set()
    assert calls == [(None, "req-123")]


@pytest.mark.anyio("asyncio")
async def test_ui_task_cancel_all_handles_row_objects(monkeypatch, tmp_path):
    from server import app as appmod
    from server import db as dbmod

    dbmod.init_db()
    dbmod.clear_tasks("pm")
    appmod._CANCEL_FLAGS.clear()
    appmod._ACTIVE_STREAMS.clear()

    # Seed two tasks with target rooms so they appear as sqlite rows
    dbmod.add_tasks_with_meta(
        "pm",
        "spec.md",
        [
            {"title": "Task A", "detail": "do A", "target_room": "dev4"},
            {"title": "Task B", "detail": "do B", "target_room": "dev5"},
        ],
    )

    cancelled: list[str] = []
    published: list[tuple[str, dict]] = []

    async def fake_cancel(room: str):
        cancelled.append(room)

    async def fake_publish(room: str, payload: dict):
        published.append((room, payload))

    monkeypatch.setattr(appmod, "_cancel_stream_for_room", fake_cancel)
    monkeypatch.setattr(appmod, "_publish_event", fake_publish)

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/ui/task/cancel_all",
        "headers": [],
    }

    async def _recv():
        return {"type": "http.request", "body": b"", "more_body": False}

    request = Request(scope, _recv)
    resp = await appmod.ui_task_cancel_all(request)

    assert resp.status_code == 204
    assert sorted(cancelled) == ["dev4", "dev5", "pm"]
    assert any(
        evt[0] == "pm" and evt[1].get("text") == "orchestrator: cancelled all tasks"
        for evt in published
    )
    assert ("pm", {"type": "log", "text": "stop requested (cancel all)"}) in published
    assert ("pm", {"type": "done"}) in published
    for room in ("dev4", "dev5"):
        assert (
            room,
            {"type": "log", "text": "orchestrator: cancel requested"},
        ) in published
        assert (room, {"type": "done"}) in published
    assert dbmod.get_setting("pm", "pm_block_agent") == "1"


@pytest.mark.anyio("asyncio")
async def test_extract_with_codex_tracks_request_id(monkeypatch):
    from server import pm_orchestrator as orchestrator

    class DummyClient:
        def __init__(self):
            self.calls = []

        async def stream_chat(self, **kwargs):
            self.calls.append(kwargs)
            yield {"type": "agent_message", "text": '{"tasks": []}'}

    dummy = DummyClient()
    monkeypatch.setattr(orchestrator, "_get_pm_codex_client", lambda provider: dummy)

    tracked: dict[str, tuple[str, str | None, str | None]] = {}
    cleared: dict[str, str] = {}

    def fake_track(room, request_id=None, thread_id=None):
        tracked["args"] = (room, request_id, thread_id)

    def fake_clear(room):
        cleared["room"] = room

    monkeypatch.setattr("server.app._track_active_stream", fake_track)
    monkeypatch.setattr("server.app._clear_active_stream", fake_clear)
    monkeypatch.setattr(
        orchestrator.uuid, "uuid4", lambda: SimpleNamespace(hex="req-test")
    )

    result = await orchestrator._extract_with_codex(
        "# Spec", room="pm", provider="codex-local"
    )

    assert result is None
    assert tracked.get("args") == ("pm", "req-test", None)
    assert cleared.get("room") == "pm"
    assert dummy.calls and dummy.calls[0].get("request_id") == "req-test"


@pytest.mark.anyio("asyncio")
async def test_pm_agent_block_prevents_generation(monkeypatch):
    from server import app as appmod
    from server import db as dbmod

    dbmod.init_db()
    dbmod.clear_tasks("pm")
    dbmod.set_setting("pm", "provider", "codex-local")
    dbmod.set_setting("pm", "pm_block_agent", "1")

    logged: list[dict] = []

    async def fake_publish(room, evt):
        if room == "pm":
            logged.append(evt)

    monkeypatch.setattr(appmod, "_publish_event", fake_publish)

    class DummyClient:
        async def stream_chat(self, **kwargs):
            raise AssertionError("codex should not be called when block active")

    monkeypatch.setattr("server.app.get_codex_local_client", lambda: DummyClient())

    await appmod._enqueue_message("pm", "[task] summary", role="pm-agent")

    assert any(
        evt.get("text") == "pm generation suppressed (cancel all active)"
        for evt in logged
    )


@pytest.mark.anyio("asyncio")
async def test_user_message_clears_pm_block(monkeypatch):
    from server import app as appmod
    from server import db as dbmod

    dbmod.init_db()
    dbmod.clear_tasks("pm")
    dbmod.set_setting("pm", "provider", "codex-local")
    dbmod.set_setting("pm", "pm_block_agent", "1")

    class DummyClient:
        async def stream_chat(self, **kwargs):
            yield {"type": "done"}

    monkeypatch.setattr("server.app.get_codex_local_client", lambda: DummyClient())

    async def fake_publish(room, evt):
        return None

    monkeypatch.setattr(appmod, "_publish_event", fake_publish)

    await appmod._enqueue_message("pm", "resume work", role="you")

    assert dbmod.get_setting("pm", "pm_block_agent") == "0"
