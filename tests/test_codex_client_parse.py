import httpx
import pytest

from server.codex_client import CodexClient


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
