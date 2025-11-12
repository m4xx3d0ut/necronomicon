import httpx
import pytest

from server.app import app


@pytest.mark.anyio("asyncio")
async def test_index_renders():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as ac:
        r = await ac.get("/")
    assert r.status_code == 200
    assert "Core Dev/PM Chat" in r.text
    assert "msgs-pm" in r.text and "msgs-dev" in r.text


@pytest.mark.anyio("asyncio")
async def test_ui_send_returns_html():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as ac:
        r = await ac.post("/ui/send/dev", data={"message": "hello"})
    assert r.status_code == 200
    assert "hello" in r.text
