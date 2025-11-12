import httpx
import pytest

from server.app import app
from server.db import add_message


@pytest.mark.anyio("asyncio")
async def test_history_load_more_messages():
    for i in range(30):
        add_message("dev", "you", f"msg-{i}")
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as ac:
        r = await ac.get("/ui/history/dev/messages", params={"skip": 0})
    assert r.status_code == 200
    assert "msg-" in r.text


@pytest.mark.anyio("asyncio")
async def test_clear_history():
    add_message("pm", "you", "to-clear")
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as ac:
        r = await ac.post("/ui/clear/pm")
        assert r.status_code == 200
        page = await ac.get("/")
    assert "to-clear" not in page.text
