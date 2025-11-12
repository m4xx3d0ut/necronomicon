import httpx
import pytest

from server.app import app


@pytest.mark.anyio("asyncio")
async def test_tree_renders():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as ac:
        r = await ac.get("/ui/tree")
    assert r.status_code == 200
    assert "<ul" in r.text


@pytest.mark.anyio("asyncio")
async def test_snippet_updates_input():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as ac:
        r = await ac.get("/ui/snippet", params={"path": "CONCEPT.md", "room": "dev"})
    assert r.status_code == 200
    assert 'id="input-dev"' in r.text
