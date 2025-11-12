import httpx
import pytest

from server.app import app
from server.db import add_event, add_message


@pytest.mark.anyio("asyncio")
async def test_history_renders_messages_and_events(tmp_path, monkeypatch):
    # Seed a few records
    add_message("pm", "you", "hello history")
    add_event("pm", "log", "previous run log")

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as ac:
        r = await ac.get("/")
    assert r.status_code == 200
    body = r.text
    assert "hello history" in body
    assert "previous run log" in body
