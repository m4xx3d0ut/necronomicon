import os
import pytest


@pytest.mark.anyio("asyncio")
async def test_start_dispatch_and_summary(monkeypatch):
    # Ensure OpenAI path is not used
    if os.environ.get("OPENAI_API_KEY"):
        monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    from server import db as dbmod
    from server.pm_orchestrator import (
        start_from_markdown,
        next_and_dispatch,
        final_summary,
        dispatch_task_by_id,
    )

    # Fresh DB state for room 'pm'
    dbmod.init_db()
    dbmod.clear_tasks("pm")

    # Seed tasks from markdown headings (fallback extractor)
    md = """
    # Alpha
    Some text
    ## Beta
    ### Gamma
    """.strip()

    await start_from_markdown("pm", "spec.md", md)
    tasks = dbmod.list_tasks("pm")
    assert len(tasks) >= 3
    assert tasks[0]["status"] == "todo"

    # Capture enqueued messages
    sent = []

    async def enqueue(room, msg, role="pm-agent"):
        sent.append((room, msg, role))

    # Dispatch the first pending task
    tid = await next_and_dispatch(enqueue, "pm")
    assert isinstance(tid, int)
    # Two messages should be sent: instruction + reminder
    assert len(sent) == 2
    assert sent[0][0] == "dev" and f"[task:{tid}]" in sent[0][1]
    # Mark it done to exercise summary path later
    dbmod.set_task_status(tid, "done")

    # Dispatch by id (explicit)
    sent.clear()
    await dispatch_task_by_id(enqueue, "pm", tid)
    assert len(sent) == 2
    assert sent[0][0] == "dev" and f"[task:{tid}]" in sent[0][1]

    # Final summary with no API key falls back to PM summary string
    sent.clear()
    await final_summary(enqueue, "pm")
    assert any(m[0] == "pm" and m[1].startswith("PM summary:") for m in sent)
