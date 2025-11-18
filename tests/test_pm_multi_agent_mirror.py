import asyncio
from contextlib import suppress

import pytest


@pytest.mark.anyio("asyncio")
async def test_mirror_requires_explicit_done_token(monkeypatch):
    from server import db as dbmod
    from server.app import _mirror_turn_to_pm, broadcast

    dbmod.init_db()
    dbmod.clear_tasks("pm")
    tid = dbmod.add_single_task("pm", "spec", "Alpha", "detail")
    dbmod.set_task_status(tid, "in_progress")

    captured = []
    events_pm = []

    async def fake_enqueue(room, msg, role="user", context=None):
        captured.append((room, msg, role))

    async def fake_publish(room, evt):
        if room == "pm":
            events_pm.append(evt)
        await broadcast.publish(room, evt)

    monkeypatch.setattr("server.app._enqueue_message", fake_enqueue)
    monkeypatch.setattr("server.app._publish_event", fake_publish)
    mirror = asyncio.create_task(
        _mirror_turn_to_pm("dev0", task_id=tid, label="DEV0", on_done=None)
    )

    await asyncio.sleep(0)

    await broadcast.publish("dev0", {"type": "reasoning", "text": "working"})
    await broadcast.publish("dev0", {"type": "done"})
    await asyncio.wait_for(mirror, timeout=1.0)

    task = dbmod.get_task(tid)
    assert task["status"] == "retry"
    assert any(
        "asked DEV" in evt.get("text", "")
        for evt in events_pm
        if evt.get("type") == "log"
    )
    assert any("Please confirm" in msg for (_, msg, _) in captured)

    mirror.cancel()
    with suppress(asyncio.CancelledError):
        await mirror


@pytest.mark.anyio("asyncio")
async def test_mirror_marks_done_with_token(monkeypatch):
    from server import db as dbmod
    from server.app import _mirror_turn_to_pm, broadcast

    dbmod.init_db()
    dbmod.clear_tasks("pm")
    tid = dbmod.add_single_task("pm", "spec", "Alpha", "detail")
    dbmod.set_task_status(tid, "in_progress")
    # Insert DEV message with explicit done token
    dbmod.add_message("dev0", "user", f"[task:{tid}] done all good")

    events_pm = []

    async def noop_enqueue(*args, **kwargs):  # noqa: ARG001
        return None

    async def fake_publish(room, evt):
        if room == "pm":
            events_pm.append(evt)
        await broadcast.publish(room, evt)

    monkeypatch.setattr("server.app._enqueue_message", noop_enqueue)
    monkeypatch.setattr("server.app._publish_event", fake_publish)
    mirror = asyncio.create_task(
        _mirror_turn_to_pm("dev0", task_id=tid, label="DEV0", on_done=None)
    )

    await asyncio.sleep(0)

    await broadcast.publish("dev0", {"type": "done"})
    await asyncio.wait_for(mirror, timeout=1.0)

    task = dbmod.get_task(tid)
    assert task["status"] == "done"
    assert any(evt.get("type") == "done" for evt in events_pm)

    mirror.cancel()
    with suppress(asyncio.CancelledError):
        await mirror
