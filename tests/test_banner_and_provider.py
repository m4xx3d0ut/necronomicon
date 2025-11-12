import importlib
import os

import httpx
import pytest


@pytest.mark.anyio("asyncio")
async def test_banner_real_apply(monkeypatch):
    monkeypatch.setenv("APPLY_REAL", "1")
    import server.app as appmod

    importlib.reload(appmod)
    transport = httpx.ASGITransport(app=appmod.app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as ac:
        r = await ac.get("/")
    assert r.status_code == 200
    assert "Apply: Real" in r.text


def test_provider_factory(monkeypatch):
    from server import providers as prov

    # Without key, falls back to echo
    monkeypatch.setenv("PROVIDER", "openai")
    if os.environ.get("OPENAI_API_KEY"):
        monkeypatch.delenv("OPENAI_API_KEY")
    p = prov.get_provider()
    assert isinstance(p, prov.EchoProvider)

    # With key, returns OpenAIProvider
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    p2 = prov.get_provider()
    assert isinstance(p2, prov.OpenAIProvider)
