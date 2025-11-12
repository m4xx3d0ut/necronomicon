import asyncio

import httpx
import pytest

from server.app import app
from server.broker import broadcast


@pytest.mark.anyio("asyncio")
async def test_ui_apply_sim_publishes_events():
    room = "dev"
    patch = "*** Begin Patch\n*** Add File: foo.txt\n+hello\n*** End Patch\n"
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as ac:
        # Subscribe to stream via broker directly to avoid SSE issues
        received = []

        async def consume():
            async for evt in broadcast.stream(room):
                received.append(evt)
                if evt.get("type") == "done":
                    break

        consumer = asyncio.create_task(consume())
        resp = await ac.post(f"/ui/apply/{room}", data={"patch": patch})
        assert resp.status_code == 204
        await asyncio.wait_for(consumer, timeout=1.0)
        types = [e.get("type") for e in received]
        assert "patch" in types and "done" in types
