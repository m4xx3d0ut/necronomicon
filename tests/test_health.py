from server.app import app

from httpx import AsyncClient
import pytest


@pytest.mark.anyio
async def test_health_ok():
    async with AsyncClient(app=app, base_url="http://testserver") as ac:
        resp = await ac.get("/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"

