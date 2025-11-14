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
        async def start_task(
            self, command: str, room: str, path: str | None = None
        ) -> str:
            return "tid-1"

        async def stream_events(self, task_id: str):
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
