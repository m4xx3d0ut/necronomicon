import httpx
import pytest

from server.app import app
from server.db import add_event, add_message


@pytest.mark.anyio("asyncio")
async def test_log_events_render_with_msg_text_wrapper():
    room = "dev"
    add_message(room, "assistant", "hello")
    add_event(room, "log", "line1\nline2")

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as ac:
        resp = await ac.get("/ui/history/dev/messages", params={"skip": 0})

    assert resp.status_code == 200
    body = resp.text
    assert 'class="msg-text"' in body
    assert "line1\nline2" in body
