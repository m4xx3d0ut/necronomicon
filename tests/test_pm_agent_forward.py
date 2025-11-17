import asyncio

import httpx
import pytest

from server import db as dbmod
from server.app import app
from server.pm_agent import PMAgent


@pytest.mark.anyio("asyncio")
async def test_pm_agent_forward_prefix(monkeypatch):
    monkeypatch.setenv("PM_AGENT_MODE", "forward")
    if not dbmod.agent_exists("dev"):
        dbmod.add_agent(kind="dev", room="dev", path=".")
    events = [{"type": "token", "text": "ok"}, {"type": "done"}]

    class DummyClient:
        async def stream_chat(self, **kwargs):
            for evt in events:
                await asyncio.sleep(0)
                yield evt

        async def aclose(self) -> None:
            return None

    from server import codex_client as cc

    cc._codex_singleton = DummyClient()  # type: ignore
    cc._codex_mode = "legacy"

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as ac:
        r = await ac.post(
            "/chat/pm", json={"message": "/to-dev implement feature X", "role": "user"}
        )
        assert r.status_code == 200

    msgs = dbmod.recent_messages("dev", limit=5)
    assert any("implement feature X" in m["message"] for m in msgs)


@pytest.mark.anyio("asyncio")
async def test_pm_agent_openai_mode(monkeypatch):
    monkeypatch.setenv("PM_AGENT_MODE", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")

    captured = {}

    class FakeResponse:
        def __init__(self) -> None:
            self._data = {"choices": [{"message": {"content": "ship it"}}]}

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return self._data

    class FakeClient:
        def __init__(self, *args, **kwargs) -> None:
            captured["kwargs"] = kwargs

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url, headers=None, json=None):
            captured["req"] = (url, headers, json)
            return FakeResponse()

    monkeypatch.setattr("server.pm_agent.httpx.AsyncClient", FakeClient)

    agent = PMAgent()
    text = await agent.maybe_forward_to_dev("status update?")
    assert text == "ship it"
    assert captured["req"][0] == "/chat/completions"
    assert captured["req"][1]["Authorization"].startswith("Bearer ")


@pytest.mark.anyio("asyncio")
async def test_pm_addressing_you_role_routes_to_named_agent(monkeypatch):
    """Messages like 'test1: /status' from the PM pane (role 'you')
    should forward to the named agent room and not be executed as PM.
    Also creates an addressed task entry for PM.
    """
    monkeypatch.setenv("PM_AGENT_MODE", "forward")
    # Ensure a DEV agent named 'test1' exists
    if not dbmod.agent_exists("test1"):
        dbmod.add_agent(kind="dev", room="test1", path=".")

    calls = {"rooms": []}

    class DummyClient:
        async def stream_chat(self, **kwargs):
            # Capture the room this turn runs in
            calls["rooms"].append(kwargs.get("room"))
            # Minimal event stream
            yield {"type": "token", "text": "ok"}
            yield {"type": "done"}

        async def aclose(self) -> None:
            return None

    from server import codex_client as cc

    dbmod.set_setting("test1", "provider", "codex-local")

    cc._codex_local_singleton = DummyClient()  # type: ignore

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as ac:
        r = await ac.post(
            "/chat/pm",
            json={"message": "test1: /status", "role": "you"},
        )
        assert r.status_code == 200

    # Allow background mirror task to flush
    await asyncio.sleep(0)

    # Verify the turn ran in the target agent room, not PM
    assert "test1" in calls["rooms"]
    assert "pm" not in calls["rooms"]

    # The target agent should have received the forwarded message
    msgs = dbmod.recent_messages("test1", limit=5)
    assert any("/status" in m["message"] for m in msgs)

    # An addressed task should be created for PM (may already be marked done)
    tasks = dbmod.list_tasks("pm")
    assert any(t["source_doc"] == "addressed" for t in tasks)
