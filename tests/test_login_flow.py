import importlib

import httpx
import pytest


@pytest.mark.anyio("asyncio")
async def test_login_sets_cookie_and_allows(monkeypatch):
    monkeypatch.setenv("BASIC_AUTH_USER", "u")
    monkeypatch.setenv("BASIC_AUTH_PASS", "p")
    import server.app as appmod

    importlib.reload(appmod)
    transport = httpx.ASGITransport(app=appmod.app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as ac:
        # form renders
        r = await ac.get("/login")
        assert r.status_code == 200
        # post credentials
        r2 = await ac.post("/login", data={"username": "u", "password": "p"})
        assert r2.status_code == 200
        # attach session cookies directly to the client to avoid per-request warning
        ac.cookies.update(r2.cookies)
        r3 = await ac.get("/")
        assert r3.status_code == 200
