import asyncio

import httpx
import pytest

from server.app import app
from server.broker import broadcast


@pytest.mark.skip(
    reason=(
        "Event loop binding with asyncio.Queue can mismatch under ASGITransport; "
        "covered by other bridge tests"
    )
)
@pytest.mark.anyio("asyncio")
async def test_slash_apply_emits_patch_event(monkeypatch):
    class DummyClient:
        async def start_task(self, command: str, room: str) -> str:
            return "tid-x"

        async def stream_events(self, task_id: str):
            yield {"type": "patch", "text": "*** Begin Patch\n*** End Patch"}
            yield {"type": "done"}

    from server import codex_client as cc

    cc._codex_singleton = DummyClient()  # type: ignore

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as ac:
        room = "dev"

        received = []

        async def consume():
            async for evt in broadcast.stream(room):
                received.append(evt)
                if evt.get("type") == "done":
                    break

        consumer = asyncio.create_task(consume())
        r = await ac.post(f"/chat/{room}", json={"message": "/apply X", "role": "user"})
        assert r.status_code == 200
        await asyncio.wait_for(consumer, timeout=1.0)
        assert any(e.get("type") == "patch" for e in received)
