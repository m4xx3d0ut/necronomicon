import json

import httpx
import pytest

from server.codex_client import CodexClient, get_codex_client


@pytest.mark.anyio("asyncio")
async def test_codex_client_parses_sse_lines():
    async def sse_content():
        yield b'data: {"type":"token","text":"abc"}\n\n'
        yield b'data: {"type":"done"}\n\n'

    def handler(request):
        if request.url.path.startswith("/codex/events/"):
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                content=sse_content(),
            )
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    client = CodexClient(base_url="http://test")
    # inject
    client._client = httpx.AsyncClient(transport=transport, base_url="http://test")  # type: ignore
    out = []
    async for evt in client.stream_events("tid-1"):
        out.append(evt)
        if evt.get("type") == "done":
            break
    assert out[0]["type"] == "token"
    assert out[-1]["type"] == "done"


@pytest.mark.anyio("asyncio")
async def test_codex_client_start_task_posts_payload():
    recorded = {}

    def handler(request):
        if request.url.path == "/codex/tasks":
            recorded["json"] = json.loads(request.content.decode())
            return httpx.Response(200, json={"id": "abc"})
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    client = CodexClient(base_url="http://test")
    client._client = httpx.AsyncClient(transport=transport, base_url="http://test")  # type: ignore

    tid = await client.start_task("/plan", "dev", path="/tmp/dev")
    assert tid == "abc"
    assert recorded["json"]["room"] == "dev"
    assert recorded["json"]["path"] == "/tmp/dev"


def test_get_codex_client_feature_flag(monkeypatch):
    from server import codex_client as cc

    cc._codex_singleton = None
    cc._codex_mode = None
    monkeypatch.setenv("FEATURE_CODEX_MCP", "0")
    client = get_codex_client()
    assert isinstance(client, CodexClient)

    cc._codex_singleton = None
    cc._codex_mode = None
    monkeypatch.setenv("FEATURE_CODEX_MCP", "1")
    from server.codex_sdk import CodexMCPClient

    client = get_codex_client()
    assert isinstance(client, CodexMCPClient)
