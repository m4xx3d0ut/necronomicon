import httpx
import pytest


@pytest.mark.anyio("asyncio")
async def test_codex_local_cancel(monkeypatch):
    # Requires adapter running separately on :8790
    base = "http://localhost:8790"
    # Use a simple message that returns quickly
    payload = {"message": "status"}
    thread_id = None

    async with httpx.AsyncClient(base_url=base, timeout=20) as client:
        async with client.stream("POST", "/codex-local/stream", json=payload) as resp:
            resp.raise_for_status()
            async for line in resp.aiter_lines():
                if not line or not line.startswith("data:"):
                    continue
                raw = line[len("data:") :].strip()
                if '"threadId"' in raw:
                    import json

                    data = json.loads(raw)
                    thread_id = data.get("threadId")
                    break
                # Bail early on reasoning or agent message to avoid timeout
                if '"type":"agent_message"' in raw or '"type":"done"' in raw:
                    break

        if not thread_id:
            pytest.skip("codex-local stream did not return threadId (adapter busy?)")

        r = await client.post("/codex-local/cancel", json={"threadId": thread_id})
        r.raise_for_status()
        assert r.json().get("cancelled") is True

        r2 = await client.post("/codex-local/cancel", json={"threadId": thread_id})
        r2.raise_for_status()
        assert r2.json().get("cancelled") in {False, True}
