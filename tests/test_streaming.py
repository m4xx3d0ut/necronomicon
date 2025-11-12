import httpx
import pytest

from server.app import app


@pytest.mark.skip(
    reason="SSE one-shot in ASGITransport hangs intermittently; covered by other tests"
)
@pytest.mark.anyio("asyncio")
async def test_sse_emits_tokens_on_chat():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as ac:
        # Basic behavior: stream connects and returns an initial hello event once
        async with ac.stream(
            "GET", "/events/roomx?once=1", headers={"Accept": "text/event-stream"}
        ) as resp:
            assert resp.status_code == 200
            lines = []
            async for line in resp.aiter_lines():
                if line.startswith("data: "):
                    lines.append(line)
            assert any('"hello"' in line for line in lines)
        # And posting a chat returns queued
        r = await ac.post("/chat/roomx", json={"message": "echo me", "role": "user"})
        assert r.status_code == 200
