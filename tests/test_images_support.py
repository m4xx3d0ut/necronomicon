import asyncio
import json
import uuid
from pathlib import Path

import httpx
import pytest

from server import db as dbmod
from server.app import _enqueue_message, app


@pytest.mark.anyio("asyncio")
async def test_ui_send_includes_images_context_not_inlined():
    transport = httpx.ASGITransport(app=app)
    img_path = "style/necronomicon_brand_pack/icon_32.png"
    payload = {
        "message": "see image",
        "context_payload": json.dumps({"images": [{"path": img_path}]}),
    }
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as ac:
        r = await ac.post("/ui/send/dev", data=payload)
        assert r.status_code == 200

    msgs = dbmod.recent_messages("dev", limit=5)
    assert msgs, "expected a stored message"
    last = msgs[-1]
    assert last["message"] == "see image"
    ctx_raw = last["context"]
    assert ctx_raw
    ctx = json.loads(ctx_raw)
    assert "images" in ctx and isinstance(ctx["images"], list)
    assert any(it.get("path") == img_path for it in ctx["images"])  # type: ignore[call-arg]


@pytest.mark.anyio("asyncio")
async def test_codex_local_receives_images_in_payload(monkeypatch, tmp_path):
    dbmod.init_db()
    room = f"dev_{uuid.uuid4().hex[:6]}"
    dbmod.add_agent(kind="dev", room=room, path=str(tmp_path))
    dbmod.set_setting(room, "provider", "codex-local")

    seen = {"kwargs": None}

    class DummyClient:
        async def stream_chat(self, **kwargs):
            seen["kwargs"] = kwargs
            yield {"type": "done"}

        async def aclose(self):
            return None

    monkeypatch.setattr("server.app.get_codex_local_client", lambda: DummyClient())

    img_rel = "style/necronomicon_brand_pack/icon_32.png"
    context = {"images": [{"path": img_rel, "display": "icon"}]}
    # enqueue a normal prompt (not a slash), with image context
    consumer = asyncio.create_task(_drain_until_done(room))
    await _enqueue_message(room, "describe the image", context=context)
    await asyncio.wait_for(consumer, timeout=1)

    kw = seen["kwargs"] or {}
    assert kw.get("message") == "describe the image"
    assert kw.get("images") == [img_rel]


async def _drain_until_done(room: str):
    from server.app import broadcast

    async for evt in broadcast.stream(room):
        if evt.get("type") == "done":
            break


def test_adapter_build_args_maps_images_and_flags(monkeypatch, tmp_path):
    # Import after monkeypatching sys.path not needed; repo root is CWD
    import tools.codex_local_adapter as ada

    # Constrain adapter root to tmp_path for this test
    monkeypatch.setattr(ada, "REPO_ROOT", Path(tmp_path))

    inside = tmp_path / "img.png"
    inside.write_bytes(b"")
    outside = Path(tmp_path).parent / "outside.png"
    outside.write_bytes(b"")

    args = ada._build_args(  # type: ignore[attr-defined]
        "prompt",
        None,
        tmp_path,
        model="gpt-5-codex",
        approval_policy="on-request",
        sandbox_mode="workspace-write",
        profile="dev",
        include_plan_tool=True,
        full_auto=True,
        danger_bypass=False,
        config=["foo=1", "bar=2"],
        images=["img.png", str(inside), str(outside)],
    )

    joined = " ".join(args)
    assert "exec --json" in joined
    assert "-m gpt-5-codex" in joined
    assert "approval_policy=on-request" in joined
    assert "-s workspace-write" in joined
    assert "-p dev" in joined
    assert "--include-plan-tool" in args
    assert "--full-auto" in args
    # One -c for approval plus configs present
    assert args.count("-c") >= 3
    # Inside image mapped; outside image filtered
    assert any(str(inside) == args[i + 1] for i, v in enumerate(args) if v == "-i")
    assert not any(str(outside) == args[i + 1] for i, v in enumerate(args) if v == "-i")
