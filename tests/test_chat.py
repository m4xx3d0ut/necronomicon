import json

import httpx
import pytest

from server.app import app


@pytest.mark.anyio("asyncio")
async def test_chat_send_persists_message(tmp_path, monkeypatch):
    # Redirect transcripts to temp dir
    monkeypatch.setenv("PYTHONHASHSEED", "0")
    from server import app as appmod

    appmod.TRANSCRIPTS_DIR = tmp_path

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as ac:
        resp = await ac.post("/chat/room1", json={"message": "hello", "role": "user"})
    assert resp.status_code == 200

    p = tmp_path / "room1.jsonl"
    assert p.exists()
    content = p.read_text().strip().splitlines()
    rec = json.loads(content[-1])
    assert rec["message"] == "hello"
    assert rec["room"] == "room1"


@pytest.mark.anyio("asyncio")
async def test_ui_send_accepts_context(monkeypatch):
    from server import db as dbmod

    room = "ctx_test"
    dbmod.clear_history(room)
    transport = httpx.ASGITransport(app=app)
    payload = {
        "message": "note",
        "context_payload": json.dumps(
            {
                "files": [
                    {
                        "path": "CONCEPT.md",
                        "display": "CONCEPT.md",
                        "content": "spec context",
                        "bytes": 12,
                        "truncated": False,
                    }
                ]
            }
        ),
    }
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as ac:
        resp = await ac.post(f"/ui/send/{room}", data=payload)
    assert resp.status_code == 200
    msgs = dbmod.recent_messages(room, limit=1)
    assert msgs[-1]["role"] == "you"
    assert "spec context" in msgs[-1]["message"]
    ctx_raw = msgs[-1]["context"]
    assert ctx_raw
    ctx = json.loads(ctx_raw)
    assert ctx["files"][0]["path"] == "CONCEPT.md"
    assert ctx["original"] == "note"
    dbmod.clear_history(room)
