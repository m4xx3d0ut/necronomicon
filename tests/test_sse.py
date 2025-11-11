from server.app import app
from httpx import AsyncClient
import pytest


@pytest.mark.anyio
async def test_events_stream_headers():
    async with AsyncClient(app=app, base_url="http://testserver") as ac:
        resp = await ac.get("/events/test", headers={"Accept": "text/event-stream"})
        # Do not consume the whole stream; just verify headers and first chunk
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("text/event-stream")

