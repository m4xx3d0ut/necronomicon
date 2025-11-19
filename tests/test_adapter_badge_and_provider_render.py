import httpx
import pytest

from server import db as dbmod
from server.app import app


@pytest.mark.anyio("asyncio")
async def test_provider_selected_in_html(monkeypatch):
    dbmod.set_setting("pm", "provider", "openai")
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as ac:
        r = await ac.get("/")
    assert r.status_code == 200
    assert 'option value="openai" selected' in r.text


@pytest.mark.anyio("asyncio")
async def test_adapter_badge_down(monkeypatch):
    # Point to an unreachable URL for version check
    monkeypatch.setenv("CODEX_ADAPTER_URL", "http://127.0.0.1:59999")
    monkeypatch.setenv("CODEX_LOCAL_URL", "http://127.0.0.1:59999")
    import importlib

    import server.app as appmod

    importlib.reload(appmod)
    transport = httpx.ASGITransport(app=appmod.app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as ac:
        r = await ac.get("/")
    assert r.status_code == 200
    assert "Adapter: Down" in r.text
