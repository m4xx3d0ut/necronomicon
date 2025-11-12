import httpx
import pytest


@pytest.mark.anyio("asyncio")
async def test_ui_apply_simulated_path(monkeypatch):
    # Ensure Real Apply is off so UI simulate path is used
    monkeypatch.delenv("APPLY_REAL", raising=False)

    from server.app import app

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
        # Send a small patch
        patch = "*** Begin Patch\n*** Add File: demo.txt\n+hello\n*** End Patch\n"
        r = await ac.post("/ui/apply/dev", data={"patch": patch})
        assert r.status_code == 204
        # A done event should be persisted in timeline; fetch recent HTML
        r2 = await ac.get("/ui/history/dev/messages?skip=0")
        assert r2.status_code == 200
        # It should include the simulated apply log line or patch echo rendered
        assert "simulate apply (UI)" in r2.text or "*** Begin Patch" in r2.text

