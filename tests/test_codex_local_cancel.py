import uuid

import httpx
import pytest


@pytest.mark.anyio("asyncio")
async def test_codex_local_cancel(monkeypatch):
    # Requires adapter running separately on :8790
    base = "http://localhost:8790"
    request_id = uuid.uuid4().hex
    payload = {"message": "status", "requestId": request_id}

    async with httpx.AsyncClient(base_url=base, timeout=20) as client:
        try:
            async with client.stream(
                "POST", "/codex-local/stream", json=payload
            ) as resp:
                resp.raise_for_status()

                cancel_resp = await client.post(
                    "/codex-local/cancel", json={"requestId": request_id}
                )
                cancel_resp.raise_for_status()
                assert cancel_resp.json().get("cancelled") is True

                async for line in resp.aiter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    raw = line[len("data:") :].strip()
                    if '"type":"done"' in raw:
                        break
        except httpx.ConnectError as exc:
            pytest.skip(f"codex-local adapter unavailable: {exc}")

        r2 = await client.post("/codex-local/cancel", json={"requestId": request_id})
        r2.raise_for_status()
        assert r2.json().get("cancelled") in {False, True}
