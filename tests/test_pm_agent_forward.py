import httpx
import pytest

from server import db as dbmod
from server.app import app


@pytest.mark.anyio("asyncio")
async def test_pm_agent_forward_prefix(monkeypatch):
    monkeypatch.setenv("PM_AGENT_MODE", "forward")
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as ac:
        r = await ac.post(
            "/chat/pm", json={"message": "/to-dev implement feature X", "role": "user"}
        )
        assert r.status_code == 200

    msgs = dbmod.recent_messages("dev", limit=5)
    assert any("implement feature X" in m["message"] for m in msgs)
