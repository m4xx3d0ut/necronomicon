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
    dbmod.init_db()
    dbmod.set_setting(room, "provider", "codex")

    class DummyClient:
        def __init__(self) -> None:
            self.prompts = []

        async def stream_chat(self, **kwargs):
            self.prompts.append(kwargs.get("message"))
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
    await _enqueue_message(room, "hello codex")
    await asyncio.wait_for(consumer, timeout=1)

    assert client.prompts == ["hello codex"]
    assert events and events[-1].get("type") == "done"


@pytest.mark.anyio("asyncio")
async def test_codex_provider_converts_plain_text(monkeypatch, tmp_path):
    dbmod.init_db()
    room = f"dev_{uuid.uuid4().hex[:6]}"
    dbmod.add_agent(kind="dev", room=room, path=".")
    dbmod.set_setting(room, "provider", "codex")

    class DummyClient:
        def __init__(self) -> None:
            self.prompts = []

        async def stream_chat(self, **kwargs):
            self.prompts.append(kwargs.get("message"))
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

    assert client.prompts == ["ship the patch"]


@pytest.mark.anyio("asyncio")
async def test_local_model_command_updates_setting(monkeypatch, tmp_path):
    dbmod.init_db()
    room = f"pm_{uuid.uuid4().hex[:6]}"
    dbmod.add_agent(kind="pm", room=room, label="PM Agent", path=".")
    dbmod.set_setting(room, "provider", "codex")
    events = []

    class FailClient:
        async def stream_chat(self, **kwargs):
            raise AssertionError("codex client should not run for /model")

    async def consume():
        async for evt in broadcast.stream(room):
            events.append(evt)
            if evt.get("type") == "done":
                break

    monkeypatch.setattr("server.app.TRANSCRIPTS_DIR", tmp_path)
    monkeypatch.setattr("server.app.get_codex_client", lambda: FailClient())

    consumer = asyncio.create_task(consume())
    await asyncio.sleep(0)
    await _enqueue_message(room, "/model gpt-5-codex high")
    await asyncio.wait_for(consumer, timeout=1)

    assert dbmod.get_setting(room, "codex_model") == "gpt-5-codex high"
    assert any("model set" in (evt.get("text") or "") for evt in events)


@pytest.mark.anyio("asyncio")
async def test_local_model_command_updates_setting_codex_local(monkeypatch, tmp_path):
    dbmod.init_db()
    room = f"pm_{uuid.uuid4().hex[:6]}"
    dbmod.add_agent(kind="pm", room=room, label="PM Agent", path=".")
    dbmod.set_setting(room, "provider", "codex-local")
    events = []

    class FailClient:
        async def stream_chat(self, **kwargs):
            raise AssertionError("codex-local client should not run for /model")

    async def consume():
        async for evt in broadcast.stream(room):
            events.append(evt)
            if evt.get("type") == "done":
                break

    monkeypatch.setattr("server.app.TRANSCRIPTS_DIR", tmp_path)
    monkeypatch.setattr("server.app.get_codex_local_client", lambda: FailClient())

    consumer = asyncio.create_task(consume())
    await asyncio.sleep(0)
    await _enqueue_message(room, "/model gpt-5-codex high")
    await asyncio.wait_for(consumer, timeout=1)

    assert dbmod.get_setting(room, "codex_model") == "gpt-5-codex high"
    assert any("model set" in (evt.get("text") or "") for evt in events)


@pytest.mark.anyio("asyncio")
async def test_status_command_emits_log(monkeypatch, tmp_path):
    dbmod.init_db()
    room = f"pm_{uuid.uuid4().hex[:6]}"
    dbmod.add_agent(kind="pm", room=room, label="PM Agent", path=".")
    dbmod.set_setting(room, "provider", "codex")
    dbmod.set_setting(room, "codex_model", "gpt-status-test")
    events = []

    class FailClient:
        async def stream_chat(self, **kwargs):
            raise AssertionError("codex client should not run for /status")

    async def consume():
        async for evt in broadcast.stream(room):
            events.append(evt)
            if evt.get("type") == "done":
                break

    monkeypatch.setattr("server.app.TRANSCRIPTS_DIR", tmp_path)
    monkeypatch.setattr("server.app.get_codex_client", lambda: FailClient())

    consumer = asyncio.create_task(consume())
    await asyncio.sleep(0)
    await _enqueue_message(room, "/status")
    await asyncio.wait_for(consumer, timeout=1)

    combined = "\n".join(
        (evt.get("text") or "") for evt in events if evt.get("type") == "log"
    )
    assert "codex status" in combined
    assert "gpt-status-test" in combined
