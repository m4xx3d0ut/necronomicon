from __future__ import annotations

import os
from typing import List, Optional

import httpx

from .db import (
    add_tasks,
    get_task,
    list_tasks,
    next_pending_task,
    set_setting,
    set_task_status,
)


async def extract_tasks_from_markdown(md: str) -> List[dict]:
    api_key = os.getenv("OPENAI_API_KEY")
    model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
    base_url = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    if not api_key:
        # Fallback: naive split by headings
        items = []
        for line in md.splitlines():
            if line.strip().startswith(("# ", "## ", "### ")):
                title = line.lstrip("#").strip()
                if title:
                    items.append({"title": title, "detail": title})
        return items or ([{"title": "Implement spec", "detail": md[:200]}])
    prompt = (
        "You are a project manager. Extract a concise ordered list of atomic dev "
        "tasks from the provided Markdown. Return JSON with an array under key "
        "'tasks', each having 'title' and 'detail'. Keep each task actionable."
    )
    try:
        async with httpx.AsyncClient(base_url=base_url, timeout=30) as ac:
            resp = await ac.post(
                "/chat/completions",
                headers={"Authorization": f"Bearer {api_key}"},
                json={
                    "model": model,
                    "messages": [
                        {"role": "system", "content": prompt},
                        {"role": "user", "content": md},
                    ],
                    "temperature": 0.2,
                },
            )
        resp.raise_for_status()
        text = resp.json()["choices"][0]["message"]["content"]
        import json as _json

        data = _json.loads(text)
        tasks = data.get("tasks") or []
        # normalize
        out = []
        for t in tasks:
            title = str(t.get("title") or t).strip()
            detail = str(t.get("detail") or title).strip()
            if title:
                out.append({"title": title, "detail": detail})
        return out
    except Exception:
        return [{"title": "Implement spec", "detail": md[:200]}]


async def start_from_markdown(room: str, source_doc: str, content: str) -> None:
    # create tasks and set orchestrator active
    tasks = await extract_tasks_from_markdown(content)
    add_tasks(room, source_doc, tasks)
    set_setting(room, "pm_active", "1")
    set_setting(room, "pm_source", source_doc)


async def next_and_dispatch(enqueue_message, room: str) -> Optional[int]:
    t = next_pending_task(room)
    if not t:
        set_setting(room, "pm_active", "0")
        return None
    set_task_status(t["id"], "in_progress")
    set_setting(room, "pm_active_task", str(t["id"]))
    # Prefix instruction with task id for clarity
    await enqueue_message("dev", f"[task:{t['id']}] {t['detail']}", role="pm-agent")
    await enqueue_message(
        "dev",
        f"Reminder: when you finish, include '[task:{t['id']}] done' in your reply.",
        role="pm-agent",
    )
    return t["id"]


async def dispatch_task_by_id(enqueue_message, room: str, task_id: int) -> None:
    row = get_task(task_id)
    if not row:
        return
    set_task_status(task_id, "in_progress")
    set_setting(room, "pm_active_task", str(task_id))
    await enqueue_message("dev", f"[task:{task_id}] {row['detail']}", role="pm-agent")
    await enqueue_message(
        "dev",
        f"Reminder: when you finish, include '[task:{task_id}] done' in your reply.",
        role="pm-agent",
    )


async def final_summary(enqueue_message, room: str) -> None:
    tasks = list_tasks(room)
    total = len(tasks)
    done = [t for t in tasks if t["status"] == "done"]
    api_key = os.getenv("OPENAI_API_KEY")
    model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
    base_url = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    summary = None
    if api_key and total > 0:
        checklist = "\n".join(
            [f"- [{'x' if t['status']=='done' else ' '}] {t['title']}" for t in tasks]
        )
        prompt = (
            "Summarize these tasks and outcomes in <= 120 words and include the "
            "checklist:\n\n" + checklist
        )
        try:
            async with httpx.AsyncClient(base_url=base_url, timeout=15) as ac:
                resp = await ac.post(
                    "/chat/completions",
                    headers={"Authorization": f"Bearer {api_key}"},
                    json={
                        "model": model,
                        "messages": [{"role": "user", "content": prompt}],
                        "temperature": 0.2,
                    },
                )
            resp.raise_for_status()
            summary = resp.json()["choices"][0]["message"]["content"]
        except Exception:
            summary = None
    text = summary or f"PM summary: {len(done)}/{total} tasks completed."
    await enqueue_message("pm", text, role="pm-agent")
    await _webhook_notify(
        {
            "type": "summary",
            "room": room,
            "done": len(done),
            "total": total,
            "text": text,
        }
    )


async def _webhook_notify(payload: dict) -> None:
    url = os.getenv("WEBHOOK_URL")
    if not url:
        return
    try:
        async with httpx.AsyncClient(timeout=5) as ac:
            await ac.post(url, json=payload)
    except Exception:
        pass


pass
