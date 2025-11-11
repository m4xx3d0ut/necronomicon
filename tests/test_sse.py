import httpx
import pytest

from server.app import app


@pytest.mark.anyio("asyncio")
async def test_events_stream_headers():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as ac:
        async with ac.stream(
            "GET", "/events/test?once=1", headers={"Accept": "text/event-stream"}
        ) as resp:
            assert resp.status_code == 200
            assert resp.headers["content-type"].startswith("text/event-stream")
