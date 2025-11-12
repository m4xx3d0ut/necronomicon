import base64
import importlib

import httpx
import pytest


@pytest.mark.anyio("asyncio")
async def test_health_no_auth_required():
    # With no env vars set, health should be open
    from server.app import app

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as ac:
        r = await ac.get("/health")
    assert r.status_code == 200


@pytest.mark.anyio("asyncio")
async def test_basic_auth_required(monkeypatch):
    monkeypatch.setenv("BASIC_AUTH_USER", "u")
    monkeypatch.setenv("BASIC_AUTH_PASS", "p")
    import server.app as appmod

    importlib.reload(appmod)  # ensure middleware uses env at runtime

    transport = httpx.ASGITransport(app=appmod.app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as ac:
        r = await ac.get("/")
        assert r.status_code == 401
        token = base64.b64encode(b"u:p").decode()
        r2 = await ac.get("/", headers={"Authorization": f"Basic {token}"})
        assert r2.status_code == 200


@pytest.mark.anyio("asyncio")
async def test_rate_limit(monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_PER_MIN", "1")
    import server.app as appmod

    importlib.reload(appmod)

    transport = httpx.ASGITransport(app=appmod.app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as ac:
        r1 = await ac.get("/health")
        r2 = await ac.get("/health")
    assert r1.status_code == 200
    assert r2.status_code == 429
