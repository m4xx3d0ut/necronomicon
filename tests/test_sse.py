import asyncio

import httpx
import pytest

from server.app import app
from server.broker import broadcast


@pytest.mark.anyio("asyncio")
async def test_events_stream_returns_initial_hello_and_done():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver", timeout=None
    ) as ac:

        async def perform_request():
            return await ac.get(
                "/events/test-room?once=1", headers={"Accept": "text/event-stream"}
            )

        async def push_event():
            await asyncio.sleep(0)
            await broadcast.publish("test-room", {"type": "token", "text": "ok"})

        resp, _ = await asyncio.gather(perform_request(), push_event())

    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")
    body = resp.text
    assert '"type":"hello"' in body
    assert '"type":"token"' in body
