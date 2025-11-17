import httpx
import pytest

from server import db as dbmod
from server.app import app


@pytest.mark.anyio("asyncio")
async def test_set_provider_saves_setting():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as ac:
        r = await ac.post("/ui/provider/dev", data={"provider": "openai"})
        assert r.status_code == 200
        assert "pane" in r.text.lower()
    assert dbmod.get_setting("dev", "provider") == "openai"


@pytest.mark.anyio("asyncio")
async def test_set_provider_codex(monkeypatch):
    dbmod.init_db()
    room = dbmod.add_agent(kind="dev")
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as ac:
        r = await ac.post(f"/ui/provider/{room}", data={"provider": "codex"})
        assert r.status_code == 200
    assert dbmod.get_setting(room, "provider") == "codex-api"
