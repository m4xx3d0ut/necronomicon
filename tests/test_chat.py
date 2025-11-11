import json
from server.app import app
from httpx import AsyncClient
import pytest


@pytest.mark.anyio
async def test_chat_send_persists_message(tmp_path, monkeypatch):
    # Redirect transcripts to temp dir
    monkeypatch.setenv("PYTHONHASHSEED", "0")
    from server import app as appmod

    appmod.TRANSCRIPTS_DIR = tmp_path

    async with AsyncClient(app=app, base_url="http://testserver") as ac:
        resp = await ac.post("/chat/room1", json={"message": "hello", "role": "user"})
    assert resp.status_code == 200

    p = tmp_path / "room1.jsonl"
    assert p.exists()
    content = p.read_text().strip().splitlines()
    rec = json.loads(content[-1])
    assert rec["message"] == "hello"
    assert rec["room"] == "room1"

