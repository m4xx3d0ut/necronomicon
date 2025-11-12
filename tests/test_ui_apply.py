import httpx
import pytest

from server import db as dbmod
from server.app import app


@pytest.mark.anyio("asyncio")
async def test_ui_apply_sim_publishes_events():
    room = "dev"
    patch = "*** Begin Patch\n*** Add File: foo.txt\n+hello\n*** End Patch\n"
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as ac:
        resp = await ac.post(f"/ui/apply/{room}", data={"patch": patch})
        assert resp.status_code == 204
    events = dbmod.recent_events(room, limit=10)
    types = [e["type"] for e in events]
    assert "patch" in types and "done" in types
