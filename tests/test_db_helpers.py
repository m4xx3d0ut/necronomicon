import uuid

from server import db as dbmod


def test_db_helper_counts_and_tasks():
    dbmod.init_db()
    room = f"cov_{uuid.uuid4().hex[:6]}"
    dbmod.clear_history(room)
    dbmod.clear_tasks(room)

    dbmod.add_message(room, "user", "hello")
    dbmod.add_message(room, "assistant", "world")
    dbmod.add_event(room, "info", "evt")

    assert dbmod.message_count(room) == 2
    msgs = dbmod.messages_chunk(room, 0, limit=2)
    assert [m["message"] for m in msgs] == ["hello", "world"]
    events = dbmod.recent_events(room)
    assert events[-1]["text"] == "evt"

    timeline = dbmod.recent_timeline(room)
    assert len(timeline) == 3
    chunk = dbmod.timeline_chunk(room, 0, limit=2)
    assert len(chunk) == 2
    assert dbmod.timeline_count(room) == 3

    dbmod.set_setting(room, "pm_active", "1")
    assert dbmod.get_setting(room, "pm_active") == "1"

    dev_room = dbmod.add_agent(kind="dev")
    assert dev_room.startswith("dev")
    pm_room = dbmod.add_agent(kind="pm")
    assert pm_room.startswith("pm")

    tasks_payload = [
        {"title": "Alpha", "detail": "Detail A"},
        {"title": "Beta", "detail": "Detail B"},
        {"title": "Gamma", "detail": "Detail C"},
    ]
    dbmod.add_tasks(room, "spec.md", tasks_payload)
    assert dbmod.pending_count(room) == 3

    tasks = dbmod.list_tasks(room)
    first = tasks[0]["id"]
    second = tasks[1]["id"]
    third = tasks[2]["id"]

    nxt = dbmod.next_pending_task(room)
    assert nxt["id"] == first

    dbmod.set_task_status(first, "failed", "boom")
    assert dbmod.failed_tasks(room)[0]["id"] == first

    assert dbmod.inc_task_retry(first) == 1
    dbmod.set_task_output(first, "logs")
    assert dbmod.get_task_output(first) == "logs"

    dbmod.set_task_status(second, "retry")
    dbmod.set_task_status(third, "done")
    counts = dbmod.tasks_counts(room)
    assert counts["retry"] == 1
    assert counts["done"] == 1

    assert dbmod.pending_count(room) == 1  # only retry task left
    assert dbmod.get_task(second)["id"] == second

    dbmod.clear_history(room)
    dbmod.clear_tasks(room)
