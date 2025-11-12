import httpx
import pytest

from server import db as dbmod
from server.app import app


@pytest.mark.anyio("asyncio")
async def test_tasks_export_returns_csv(monkeypatch):
    # seed a couple tasks
    dbmod.add_tasks(
        "pm",
        "spec.md",
        [
            {"title": "A", "detail": "Do A"},
            {"title": "B", "detail": "Do B"},
        ],
    )
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as ac:
        r = await ac.get("/ui/tasks/pm/export?filter=all")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/csv")
    assert "id,seq,title,detail,status,retry_count,last_error" in r.text.splitlines()[0]
