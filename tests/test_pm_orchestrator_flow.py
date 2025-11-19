import json
import os
import uuid
from pathlib import Path

import pytest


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
        async def cancel_thread(self, thread_id):
            calls.append(thread_id)

    monkeypatch.setattr(
        "server.app.get_codex_local_client", lambda: DummyClient()
    )

    ev = appmod._cancel_event_for("devx")
    assert not ev.is_set()

    await appmod._cancel_stream_for_room("devx")

    assert ev.is_set()
    assert calls == ["thread-abc"]
