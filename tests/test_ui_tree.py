import httpx
import pytest

from server.app import app


@pytest.mark.anyio("asyncio")
async def test_tree_root_lists_items():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as ac:
        resp = await ac.get("/ui/tree")
    assert resp.status_code == 200
    body = resp.text
    assert '<ul class="tree"' in body
    assert "server" in body


@pytest.mark.anyio("asyncio")
async def test_tree_nested_contains_lazy_placeholder():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as ac:
        resp = await ac.get("/ui/tree", params={"rel": "web"})
    assert resp.status_code == 200
    body = resp.text
    assert "tree-placeholder" in body
    assert 'hx-trigger="toggle from:closest details once"' in body
