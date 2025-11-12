import httpx
import pytest

from server.app import app


@pytest.mark.skip(
    reason="ASGITransport + SSE one-shot hangs; covered by streaming test"
)
@pytest.mark.anyio("asyncio")
async def test_events_stream_headers():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as ac:
        resp = await ac.get(
            "/events/test?once=1", headers={"Accept": "text/event-stream"}
        )
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("text/event-stream")
        assert "data:" in resp.text
