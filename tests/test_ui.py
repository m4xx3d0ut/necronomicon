import httpx
import pytest

from server.app import app


@pytest.mark.anyio("asyncio")
async def test_index_renders():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as ac:
        r = await ac.get("/")
    assert r.status_code == 200
    assert "Necronomicon" in r.text
    assert "msgs-pm" in r.text
    assert "msgs-dev" not in r.text
    assert 'id="pane-right"' in r.text
    assert "Add a DEV agent" in r.text
    assert "data-files-form" in r.text
    assert 'id="files-rel-select"' in r.text
    assert "<option value=" in r.text


@pytest.mark.anyio("asyncio")
async def test_ui_send_returns_html():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as ac:
        r = await ac.post("/ui/send/dev", data={"message": "hello"})
    assert r.status_code == 200
    assert "hello" in r.text


@pytest.mark.anyio("asyncio")
async def test_pm_pane_renders_run_spec_for_each_pm_room():
    from server import db as dbmod

    room = dbmod.add_agent(kind="pm")
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as ac:
        r = await ac.get(f"/ui/pane/{room}")
    assert r.status_code == 200
    assert f'id="tasks-{room}"' in r.text
    assert "<summary>Run Spec</summary>" not in r.text


@pytest.mark.anyio("asyncio")
async def test_pm_tasks_fragment_includes_run_spec_controls():
    from server import db as dbmod

    room = dbmod.add_agent(kind="pm")
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as ac:
        r = await ac.get(f"/ui/tasks/{room}")
    assert r.status_code == 200
    assert "data-run-spec-form" in r.text
    assert "<strong>Run Spec</strong>" in r.text


@pytest.mark.anyio("asyncio")
async def test_dev_pane_shows_cwd_details():
    from server import db as dbmod

    room = dbmod.add_agent(kind="dev", path="tests")
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as ac:
        r = await ac.get(f"/ui/pane/{room}")
    assert r.status_code == 200
    assert "<summary>CWD</summary>" in r.text
    assert 'class="cwd-path">tests</code>' in r.text
