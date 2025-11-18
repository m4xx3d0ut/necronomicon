import json

import pytest


@pytest.mark.anyio("asyncio")
async def test_codex_pm_extract_tasks(monkeypatch):
    # Use Codex for PM planning
    monkeypatch.setenv("FEATURE_CODEX_PM", "1")
    monkeypatch.setenv("PROVIDER", "codex")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    # Dummy Codex client that returns a single JSON agent_message
    class DummyClient:
        async def stream_chat(self, **kwargs):
            payload = {"tasks": [{"title": "Alpha", "detail": "Do alpha"}]}
            yield {"type": "agent_message", "text": json.dumps(payload)}
            yield {"type": "done"}

        async def aclose(self):
            return None

    monkeypatch.setattr("server.codex_client.get_codex_client", lambda: DummyClient())

    from server.pm_orchestrator import extract_tasks_from_markdown

    tasks, schema = await extract_tasks_from_markdown("# Spec\n- work", room="pm_codex")
    assert schema == "legacy"
    assert tasks and isinstance(tasks, list)
    assert tasks[0]["title"] == "Alpha"
    assert tasks[0]["detail"].lower().startswith("do alpha")


@pytest.mark.anyio("asyncio")
async def test_codex_pm_final_summary(monkeypatch):
    # Enable Codex PM mode
    monkeypatch.setenv("FEATURE_CODEX_PM", "1")
    monkeypatch.setenv("PROVIDER", "codex")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    class DummyClient:
        async def stream_chat(self, **kwargs):
            # Produce a concise summary
            yield {"type": "agent_message", "text": "Codex summary: all good."}
            yield {"type": "done"}

        async def aclose(self):
            return None

    monkeypatch.setattr("server.codex_client.get_codex_client", lambda: DummyClient())

    from server import db as dbmod
    from server.pm_orchestrator import final_summary

    room = "pm_codex_sum"
    dbmod.init_db()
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

    sent = []

    async def enqueue(room_name, msg, role="pm-agent"):
        sent.append((room_name, msg, role))

    await final_summary(enqueue, room)
    assert any("Codex summary" in m[1] for m in sent)
