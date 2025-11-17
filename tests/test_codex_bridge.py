import asyncio

import httpx
import pytest

from server.app import app
from server.broker import broadcast


@pytest.mark.anyio("asyncio")
async def test_slash_command_uses_codex_adapter(monkeypatch):
    # Monkeypatch CodexClient methods to avoid network
    events = [
        {"type": "token", "text": "patch"},
        {"type": "done"},
    ]

    class DummyClient:
        async def stream_chat(self, **kwargs):
            for evt in events:
                await asyncio.sleep(0)
                yield evt

        async def aclose(self) -> None:
            return None

    # Inject singleton
    from server import codex_client as cc
    from server import db as dbmod

    dbmod.init_db()
    dbmod.set_setting("dev", "provider", "codex-local")

    cc._codex_local_singleton = DummyClient()  # type: ignore

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as ac:
        # Subscribe to broker directly to avoid SSE flakiness
        room = "dev"

        received = []

        async def consume():
            async for evt in broadcast.stream(room):
                received.append(evt)
                if evt.get("type") == "done":
                    break

        consumer = asyncio.create_task(consume())

        resp = await ac.post(
            f"/chat/{room}", json={"message": "/open FEAT.md", "role": "user"}
        )
        assert resp.status_code == 200

        await asyncio.wait_for(consumer, timeout=1.0)
        types = [e.get("type") for e in received]
        assert "token" in types and "done" in types
