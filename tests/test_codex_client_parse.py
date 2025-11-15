import json

import httpx
import pytest

from server.codex_client import CodexClient, get_codex_client


@pytest.mark.anyio("asyncio")
async def test_codex_client_stream_chat_parses_sse():
    async def sse_content():
        yield b'data: {"type":"thread","threadId":"t-1"}\n\n'
        yield b'data: {"type":"token","text":"hello"}\n\n'
        yield b'data: {"type":"done"}\n\n'

    def handler(request):
        if request.method == "POST" and request.url.path == "/codex/message/stream":
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                content=sse_content(),
            )
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    client = CodexClient(base_url="http://test")
    client._client = httpx.AsyncClient(transport=transport, base_url="http://test")  # type: ignore
    out = []
    async for evt in client.stream_chat(room="dev", message="hi"):
        out.append(evt)
        if evt.get("type") == "done":
            break
    assert out[0]["type"] == "thread"
    assert out[1]["type"] == "token"
    assert out[-1]["type"] == "done"


@pytest.mark.anyio("asyncio")
async def test_codex_client_stream_chat_passes_options():
    captured: dict[str, object] = {}

    def handler(request):
        if request.method == "POST" and request.url.path == "/codex/message/stream":
            captured["json"] = json.loads(request.content.decode())

            async def fake_stream():
                yield b'data: {"type":"done"}\n\n'

            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                content=fake_stream(),
            )
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    client = CodexClient(base_url="http://test")
    client._client = httpx.AsyncClient(transport=transport, base_url="http://test")  # type: ignore
    async for evt in client.stream_chat(
        room="pm",
        message="/noop",
        sandbox_mode="workspace-write",
        approval_policy="on-request",
        model="gpt-x",
        network_access_enabled=True,
    ):
        if evt.get("type") == "done":
            break

    payload = captured.get("json")
    assert payload is not None
    assert payload["sandboxMode"] == "workspace-write"
    assert payload["approvalPolicy"] == "on-request"
    assert payload["model"] == "gpt-x"
    assert payload["networkAccessEnabled"] is True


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
