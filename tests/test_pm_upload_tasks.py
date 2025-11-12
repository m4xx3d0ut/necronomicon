import httpx
import pytest

from server import db as dbmod
from server.app import app


@pytest.mark.anyio("asyncio")
async def test_upload_creates_tasks(tmp_path, monkeypatch):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as ac:
        files = {"file": ("spec.md", b"# Task A\n## Task B\n")}
        r = await ac.post("/ui/upload/pm", files=files)
        assert r.status_code in (200, 204)
    tasks = dbmod.list_tasks("pm")
    assert len(tasks) >= 2
