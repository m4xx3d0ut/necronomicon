import httpx
import pytest

from server import db as dbmod
from server.app import app
from server.workspaces import ensure_pm_workspace


@pytest.mark.anyio("asyncio")
async def test_copy_from_dev_endpoint(tmp_path, monkeypatch):
    db_path = tmp_path / "data.db"
    dbmod.set_db_path(db_path)
    dbmod.init_db()
    monkeypatch.setenv("PM_WORKDIRS", str(tmp_path / "pm-root"))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "pm-root"))
    dbmod.ensure_default_agents()

    dev_path = tmp_path / "devrepo"
    dev_path.mkdir()
    (dev_path / "notes.txt").write_text("hello", encoding="utf-8")
    dbmod.add_agent(kind="dev", room="devcopy", label="DEV", path=str(dev_path))

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as ac:
        resp = await ac.post(
            "/api/task_registry/copy_from_dev",
            json={
                "dev_room": "devcopy",
                "source_path": "notes.txt",
                "dest_path": "staging/notes.txt",
            },
        )
    assert resp.status_code == 200
    data = resp.json()
    assert data["copied"] == "file"

    ensure_pm_workspace("pm", "PM Agent")
    copied = tmp_path / "pm-root" / "default" / "staging" / "notes.txt"
    assert copied.read_text(encoding="utf-8") == "hello"


@pytest.mark.anyio("asyncio")
async def test_copy_from_dev_accepts_repo_prefix(tmp_path, monkeypatch):
    db_path = tmp_path / "data.db"
    dbmod.set_db_path(db_path)
    dbmod.init_db()
    monkeypatch.setenv("PM_WORKDIRS", str(tmp_path / "pm-root"))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "pm-root"))
    dbmod.ensure_default_agents()

    dev_path = tmp_path / "devrepo"
    dev_path.mkdir()
    (dev_path / "notes.txt").write_text("hello", encoding="utf-8")
    dbmod.add_agent(kind="dev", room="devcopy", label="DEV", path=str(dev_path))

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as ac:
        resp = await ac.post(
            "/api/task_registry/copy_from_dev",
            json={
                "dev_room": "devcopy",
                "source_path": "repos/devrepo/notes.txt",
                "dest_path": "staging/notes.txt",
            },
        )
    assert resp.status_code == 200
    data = resp.json()
    assert data["copied"] == "file"

    ensure_pm_workspace("pm", "PM Agent")
    copied = tmp_path / "pm-root" / "default" / "staging" / "notes.txt"
    assert copied.read_text(encoding="utf-8") == "hello"
