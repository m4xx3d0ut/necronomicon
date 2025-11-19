import asyncio

import pytest


@pytest.mark.anyio("asyncio")
async def test_mirror_marks_done_on_ack_token(monkeypatch):
    # Arrange: single in-progress task targeting dev1
    from server import db as dbmod
    from server.app import _mirror_turn_to_pm
    from server.broker import broadcast

    # Create one task and mark in_progress with target_room=dev1
    dbmod.add_tasks_with_meta(
        "pm",
        source_doc="test",
        items=[
            {
                "title": "T1",
                "detail": "Do thing",
                "target_room": "dev1",
                "agent_label": "DEV1",
            }
        ],
    )
    tasks = dbmod.list_tasks("pm")
    tid = int(tasks[0]["id"])  # first task
    dbmod.set_task_status(tid, "in_progress")

    # Act: start mirror and publish an agent_message with [task:N] done
    mirror_task = asyncio.create_task(
        _mirror_turn_to_pm("dev1", task_id=tid, label="DEV1")
    )
    # Ensure the mirror has subscribed before publishing
    await asyncio.sleep(0)
    await broadcast.publish(
        "dev1",
        {
            "type": "agent_message",
            "text": f"[task:{tid}] done finished",
        },
    )

    # Let the mirror handle and exit
    await asyncio.wait_for(mirror_task, timeout=1.0)

    # Assert: task is marked done
    row = dbmod.get_task(tid)
    assert row and row["status"] == "done"


@pytest.mark.anyio("asyncio")
async def test_mirror_marks_single_in_progress_on_done_event(monkeypatch):
    # Arrange: single in-progress task for dev0, no ack token
    from server import db as dbmod
    from server.app import _mirror_turn_to_pm
    from server.broker import broadcast

    dbmod.clear_tasks("pm")
    dbmod.add_tasks_with_meta(
        "pm",
        source_doc="test",
        items=[
            {
                "title": "T2",
                "detail": "Do other",
                "target_room": "dev0",
                "agent_label": "DEV0",
            }
        ],
    )
    tid = int(dbmod.list_tasks("pm")[0]["id"])  # first task
    dbmod.set_task_status(tid, "in_progress")

    mirror_task = asyncio.create_task(
        _mirror_turn_to_pm("dev0", task_id=tid, label="DEV0")
    )
    await asyncio.sleep(0)
    # Publish a plain done event without ack token
    await broadcast.publish("dev0", {"type": "done"})
    await asyncio.wait_for(mirror_task, timeout=1.0)

    row = dbmod.get_task(tid)
    assert row and row["status"] == "retry"
