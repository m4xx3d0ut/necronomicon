import asyncio
import uuid

import pytest

from server import db as dbmod
from server.app import _enqueue_message, broadcast


@pytest.mark.anyio("asyncio")
async def test_enqueue_message_streams_provider_tokens(monkeypatch, tmp_path):
    dbmod.init_db()
    room = f"room_{uuid.uuid4().hex[:6]}"
    events = []
    monkeypatch.setenv("PROVIDER", "echo")

    class DummyProvider:
        def __init__(self) -> None:
            self.prompts = []

        async def stream(self, prompt: str):
            self.prompts.append(prompt)
            yield "foo"
            yield "bar"

    provider = DummyProvider()

    async def consume():
        async for evt in broadcast.stream(room):
            events.append(evt)
            if evt.get("type") == "done":
                break

    monkeypatch.setattr("server.app.TRANSCRIPTS_DIR", tmp_path)
    monkeypatch.setattr("server.app.get_provider_by_name", lambda name: provider)

    consumer = asyncio.create_task(consume())
    await _enqueue_message(room, "hello world")
    await asyncio.wait_for(consumer, timeout=1)

    assert provider.prompts == ["hello world"]
    assert [e.get("type") for e in events] == ["token", "token", "done"]


@pytest.mark.anyio("asyncio")
async def test_enqueue_message_runs_codex_stream(monkeypatch, tmp_path):
    room = f"cmd_{uuid.uuid4().hex[:6]}"
    events = []

    class DummyClient:
        def __init__(self) -> None:
            self.started = []

        async def start_task(self, command: str, room: str, path=None) -> str:
            self.started.append((command, room, path))
            return "tid-99"

        async def stream_events(self, task_id: str):
            yield {"type": "token", "text": "patch"}
            yield {"type": "done"}

    client = DummyClient()

    async def consume():
        async for evt in broadcast.stream(room):
            events.append(evt)
            if evt.get("type") == "done":
                break

    monkeypatch.setattr("server.app.TRANSCRIPTS_DIR", tmp_path)
    monkeypatch.setattr("server.app.get_codex_client", lambda: client)

    consumer = asyncio.create_task(consume())
    await _enqueue_message(room, "/echo hi")
    await asyncio.wait_for(consumer, timeout=1)

    assert client.started and client.started[0][0] == "/echo hi"
    assert events and events[-1].get("type") == "done"


@pytest.mark.anyio("asyncio")
async def test_codex_provider_converts_plain_text(monkeypatch, tmp_path):
    dbmod.init_db()
    room = f"dev_{uuid.uuid4().hex[:6]}"
    dbmod.add_agent(kind="dev", room=room, path=".")
    dbmod.set_setting(room, "provider", "codex")

    class DummyClient:
        def __init__(self) -> None:
            self.started = []

        async def start_task(self, command: str, room: str, path=None) -> str:  # type: ignore[override]
            self.started.append(command)
            return "tid-codex"

        async def stream_events(self, task_id: str):
            yield {"type": "token", "text": "ok"}
            yield {"type": "done"}

    client = DummyClient()

    async def consume():
        async for evt in broadcast.stream(room):
            if evt.get("type") == "done":
                break

    monkeypatch.setattr("server.app.TRANSCRIPTS_DIR", tmp_path)
    monkeypatch.setattr("server.app.get_codex_client", lambda: client)

    consumer = asyncio.create_task(consume())
    await _enqueue_message(room, "ship the patch")
    await asyncio.wait_for(consumer, timeout=1)

    assert client.started and client.started[0].startswith("/chat ")
