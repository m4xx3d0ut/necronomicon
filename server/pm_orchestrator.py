from __future__ import annotations

import json
import os
import re
import subprocess
import uuid
from pathlib import Path
from typing import Any, Callable, List, Optional

import httpx

from .db import (
    add_agent,
    add_tasks,
    add_tasks_with_meta,
    get_agent,
    get_agent_by_label,
    get_setting,
    get_task,
    list_tasks,
    set_setting,
    set_task_status,
    update_agent_path,
)
from .fs import get_repo_choices
from .run_spec_parser import RunSpecError, parse_run_spec
from .workspaces import ensure_pm_workspace, link_repo_into_workspace

SCHEMA_MULTI = "multi-agent-v1"


def _is_integration_label(label: str | None) -> bool:
    if not label:
        return False
    low = label.strip().lower()
    return low.startswith("integ") or low == "pm"


def _resolve_agent_for_label(label: str) -> Optional[dict]:
    row = get_agent_by_label(label)
    if not row:
        return None
    data = dict(row)
    if (data.get("kind") or "").lower() != "dev":
        return None
    raw_path = data.get("path")
    normalized = _canonical_repo_path(raw_path)
    if normalized and normalized != raw_path:
        try:
            update_agent_path(data["room"], normalized)
            data["path"] = normalized
        except Exception:
            pass
    return data


def _repo_path_for_hint(hint: str) -> Optional[str]:
    if not hint:
        return None
    choices = get_repo_choices()
    for c in choices:
        if not isinstance(c, dict):
            continue
        label = (c.get("label") or "").strip().lower()
        value = (c.get("value") or "").strip()
        if hint.strip().lower() == label or hint.strip() == value:
            try:
                return str(Path(value).expanduser().resolve())
            except Exception:
                return value
    return None


def _canonical_repo_path(path: str | None) -> str | None:
    if not path:
        return None
    try:
        return str(Path(path).expanduser().resolve())
    except Exception:
        return path


def _mount_repo_for_pm(repo_path: str) -> str:
    repo_path = _canonical_repo_path(repo_path) or repo_path
    _ensure_repo_exists(repo_path)
    pm_ws = Path(ensure_pm_workspace("pm", "PM Agent")).expanduser().resolve()
    mount = link_repo_into_workspace(pm_ws, repo_path, alias=Path(repo_path).name)
    return str(mount)


def _ensure_repo_exists(path_str: str) -> None:
    p = Path(path_str).expanduser().resolve()
    if not p.exists():
        p.mkdir(parents=True, exist_ok=True)
    # initialize git if needed
    if not (p / ".git").exists():
        try:
            subprocess.run(["git", "init", "-b", "main"], cwd=str(p), check=True)
        except Exception:
            subprocess.run(["git", "init"], cwd=str(p), check=False)


def _ensure_agent_docs(target_rooms: list[str], tasks: list[dict]) -> None:
    """Create or refresh AGENTS.md and PLAN.md for target dev rooms."""

    for room in target_rooms:
        if not room:
            continue
        ag = get_agent(room)
        if not ag or (ag["kind"] or "dev").lower() != "dev":
            continue
        path = ag["path"] or "."
        try:
            from .app import create_agents_md_for_room

            create_agents_md_for_room(room, target="dev", path=path, force=True)
        except Exception:
            pass
        try:
            ws = Path(path).expanduser().resolve()
            plan_path = ws / "PLAN.md"
            relevant = [t for t in tasks if (t.get("target_room") or "dev") == room]
            lines = [f"# Plan for {room}", "", "## Tasks", ""]
            for t in relevant:
                status = t.get("status", "todo")
                title = t.get("title") or t.get("detail") or "Task"
                lines.append(f"- [{status}] {title}")
            lines.append("\n## Notes\n- Update as you progress.")
            plan_path.write_text("\n".join(lines), encoding="utf-8")
        except Exception:
            pass


def _normalize_provider(value: str | None) -> str:
    raw = (value or "codex-local").strip().lower()
    if not raw:
        return "codex-local"
    if raw == "codex":
        return "codex-api"
    return raw


def _provider_for_room(room: str) -> str:
    try:
        from .db import get_setting as _get_setting

        return _normalize_provider(
            _get_setting(room, "provider") or os.getenv("PROVIDER")
        )
    except Exception:
        return _normalize_provider(os.getenv("PROVIDER"))


def _get_pm_codex_client(provider: str):
    """Return the appropriate Codex client for the PM room provider."""
    from .codex_client import get_codex_client, get_codex_local_client

    return get_codex_local_client() if provider == "codex-local" else get_codex_client()


async def _extract_with_codex(
    md: str, room: str, provider: str
) -> Optional[List[dict]]:
    """Attempt task extraction via Codex provider (API or local).

    Returns a list of normalized tasks or None on failure so caller can fallback.
    """
    client = _get_pm_codex_client(provider)
    request_id: Optional[str] = None
    tracker = None
    clearer = None
    if provider == "codex-local":
        from .app import _clear_active_stream, _track_active_stream  # lazy import

        tracker = _track_active_stream
        clearer = _clear_active_stream
        request_id = uuid.uuid4().hex
        tracker(room, request_id=request_id)
    prompt = (
        "You are a project manager. Extract a concise ordered list of atomic dev "
        "tasks from the provided Markdown. Return JSON with an array under key "
        "'tasks', each having 'title' and 'detail'. Return ONLY JSON.\n\n" + md
    )
    buf: List[str] = []
    stream_kwargs = {"room": room, "message": prompt, "include_plan_tool": True}
    if request_id:
        stream_kwargs["request_id"] = request_id
    try:
        async for evt in client.stream_chat(**stream_kwargs):
            et = evt.get("type")
            if et == "agent_message" and isinstance(evt.get("text"), str):
                buf.append(evt.get("text"))
            elif et == "error":
                # Give up quickly so we can fallback
                return None
        raw = ("".join(buf)).strip()
        if not raw:
            return None
        import json as _json

        try:
            data = _json.loads(raw)
        except Exception:
            # best-effort: try to extract a JSON object substring
            import re as _re

            m = _re.search(r"\{[\s\S]*\}", raw)
            if not m:
                return None
            data = _json.loads(m.group(0))
        tasks = data.get("tasks") or []
        out: List[dict] = []
        for t in tasks:
            title = str((t.get("title") if isinstance(t, dict) else t) or "").strip()
            detail = str(
                (t.get("detail") if isinstance(t, dict) else title) or ""
            ).strip()
            if title:
                out.append({"title": title, "detail": detail or title})
        return out or None
    except Exception:
        return None
    finally:
        if clearer:
            clearer(room)


async def extract_tasks_from_markdown(
    md: str, room: str = "pm"
) -> tuple[List[dict], str]:
    is_candidate_run_spec = "---" in md or bool(
        re.search(r"^#\s+[A-Z0-9_-]+:\s+", md, flags=re.MULTILINE)
    )
    if is_candidate_run_spec:
        try:
            blocks = parse_run_spec(md)
            items: list[dict[str, Any]] = []
            seq = 1
            for b_idx, block in enumerate(blocks):
                if _is_integration_label(block.label):
                    target_room = "pm"
                    target_path = None
                else:
                    agent = _resolve_agent_for_label(block.label)
                    repo_path = _canonical_repo_path(
                        _repo_path_for_hint(block.repo_hint or block.label)
                    )
                    if not agent and repo_path:
                        _mount_repo_for_pm(repo_path)
                        add_agent(
                            kind="dev",
                            room=str(block.label).lower(),
                            label=block.label,
                            path=repo_path,
                        )
                        agent = _resolve_agent_for_label(block.label)
                    if not agent:
                        raise RunSpecError(
                            f"Unknown agent label '{block.label}'. Map it first."
                        )
                    target_room = (agent.get("room") if agent else None) or str(
                        block.label
                    ).lower()
                    target_path = (agent.get("path") if agent else None) or repo_path
                    if not target_path:
                        raise RunSpecError(
                            f"Unknown agent label '{block.label}'. Map it first."
                        )
                for t in block.tasks:
                    deps = list(
                        {*block.depends_on_labels, *(t.depends_on_labels or [])}
                    )
                    items.append(
                        {
                            "seq": seq,
                            "title": t.title,
                            "detail": t.detail,
                            "status": "todo",
                            "agent_label": block.label,
                            "target_room": target_room,
                            "target_path": target_path,
                            "block_seq": b_idx,
                            "parent_path": t.path,
                            "depends_on": deps,
                            "source_schema": SCHEMA_MULTI,
                        }
                    )
                    seq += 1
            return items, SCHEMA_MULTI
        except RunSpecError:
            # Propagate for caller to surface to the user
            raise

    # Prefer Codex when explicitly enabled and PM provider is codex
    codex_pm_enabled = os.getenv("FEATURE_CODEX_PM", "0").strip().lower() in {
        "1",
        "true",
        "on",
    }
    provider = _provider_for_room(room)
    is_codex = provider.startswith("codex")
    if codex_pm_enabled and is_codex:
        tasks = await _extract_with_codex(md, room, provider)
        if tasks:
            return tasks, "legacy"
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
        return items or ([{"title": "Implement spec", "detail": md[:200]}]), "legacy"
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
        data = json.loads(text)
        tasks = data.get("tasks") or []
        # normalize
        out = []
        for t in tasks:
            title = str(t.get("title") or t).strip()
            detail = str(t.get("detail") or title).strip()
            if title:
                out.append({"title": title, "detail": detail})
        return out, "legacy"
    except Exception:
        return ([{"title": "Implement spec", "detail": md[:200]}]), "legacy"


async def start_from_markdown(
    room: str,
    source_doc: str,
    content: str,
    *,
    activate: bool = True,
) -> list[dict[str, str]]:
    # Snapshot agents before in case Run Spec seeding adds new DEV agents
    try:
        from .db import list_agents as _list_agents  # lazy import

        before_rows = _list_agents(include_archived=True)
        before_dev = {
            r["room"] for r in before_rows if (r["kind"] or "").lower() == "dev"
        }
    except Exception:
        before_dev = set()
    created_agents: list[dict[str, str]] = []

    # create tasks and set orchestrator active
    tasks, schema = await extract_tasks_from_markdown(content, room)
    if tasks and schema == SCHEMA_MULTI:
        # Validate that referenced dev agents have known repo hints
        target_labels = {t.get("agent_label") for t in tasks if t.get("agent_label")}
        missing: list[str] = []
        for lbl in target_labels:
            if not lbl:
                continue
            if lbl.strip().lower() == "pm":
                continue
            # resolve repo by hint or label
            repo_hint = None
            for t in tasks:
                if t.get("agent_label") == lbl and t.get("target_path"):
                    repo_hint = Path(t.get("target_path")).name
                    break
            if not repo_hint:
                repo_hint = lbl.lower()
            repo_path = _canonical_repo_path(_repo_path_for_hint(repo_hint))
            if not repo_path:
                missing.append(lbl)
                continue
            _ensure_repo_exists(repo_path)
            _mount_repo_for_pm(repo_path)
            ag_row = get_agent(lbl.lower()) or get_agent_by_label(lbl)
            if not ag_row:
                add_agent(
                    kind="dev",
                    room=lbl.lower(),
                    label=lbl,
                    path=repo_path,
                )
        if missing:
            raise RunSpecError(
                "Run Spec references agents not seeded in config repos: "
                + ", ".join(sorted(set(missing)))
            )
    if schema == SCHEMA_MULTI:
        add_tasks_with_meta(room, source_doc, tasks)
        # Ensure AGENTS.md and PLAN.md for referenced dev agents
        target_rooms = sorted(
            {t.get("target_room") for t in tasks if t.get("target_room")}
        )
        _ensure_agent_docs(target_rooms, tasks)
    else:
        add_tasks(room, source_doc, tasks)
    set_setting(room, "pm_source", source_doc)
    set_setting(room, "pm_run_schema", schema)
    if activate:
        set_setting(room, "pm_active", "1")
        set_setting(room, "pm_block_agent", "0")
    else:
        set_setting(room, "pm_active", "0")
    set_setting(room, "pm_active_task", "")

    # If new DEV agents were created as part of Run Spec processing, notify UI
    try:
        from .app import _publish_event as _publish  # lazy to avoid circulars
        from .db import list_agents as _list_agents  # re-import to avoid early binding

        after_rows = _list_agents(include_archived=True)
        created = [
            {
                "room": r["room"],
                "label": r["label"],
                "path": r["path"],
            }
            for r in after_rows
            if (r["kind"] or "").lower() == "dev" and r["room"] not in before_dev
        ]
        if created:
            created_agents = created
            await _publish(
                "pm",
                {
                    "type": "agents_changed",
                    "data": {"source": "run_spec", "created": created},
                    "text": "Agents updated from Run Spec.",
                },
            )
    except Exception:
        # Non-fatal: UI can still be refreshed manually
        pass

    return created_agents


async def dispatch_ready_tasks(
    enqueue_message,
    room: str,
    on_dispatch: Callable[[dict], Any] | None = None,
) -> List[dict]:
    tasks = [dict(t) for t in list_tasks(room)]
    pending = [t for t in tasks if t["status"] in ("todo", "retry")]
    if not pending:
        set_setting(room, "pm_active", "0")
        return []

    schema = get_setting(room, "pm_run_schema") or "legacy"
    dispatched: list[dict] = []

    if schema != SCHEMA_MULTI:
        t = pending[0]
        set_task_status(t["id"], "in_progress")
        set_setting(room, "pm_active", "1")
        set_setting(room, "pm_active_task", str(t["id"]))
        await enqueue_message("dev", f"[task:{t['id']}] {t['detail']}", role="pm-agent")
        await enqueue_message(
            "dev",
            (
                f"Reminder: when you finish, include '[task:{t['id']}] done' "
                "and a one-line summary."
            ),
            role="pm-agent",
        )
        dispatched.append(dict(t))
        if on_dispatch:
            await on_dispatch(dict(t))
        return dispatched

    in_progress_rooms = {
        (t["target_room"] or "dev") for t in tasks if t["status"] == "in_progress"
    }
    non_integ = [t for t in tasks if not _is_integration_label(t.get("agent_label"))]
    non_integ_pending = [
        t for t in non_integ if t["status"] in {"todo", "retry", "in_progress"}
    ]
    non_integ_failed = [t for t in non_integ if t["status"] == "failed"]

    for t in sorted(pending, key=lambda x: ((x["block_seq"] or 0), x["seq"])):
        target_room = t.get("target_room") or "dev"
        if target_room in in_progress_rooms:
            continue
        if _is_integration_label(t.get("agent_label")):
            if non_integ_failed:
                continue
            if non_integ_pending:
                continue
        set_task_status(t["id"], "in_progress")
        set_setting(room, "pm_active", "1")
        set_setting(room, "pm_active_task", str(t["id"]))
        if target_room == "pm":
            await enqueue_message(
                room,
                f"[task:{t['id']}] integration: {t['detail']}",
                role="pm-agent",
            )
        else:
            await enqueue_message(
                target_room,
                f"[task:{t['id']}] {t['detail']}",
                role="pm-agent",
            )
            await enqueue_message(
                target_room,
                (
                    f"Reminder: when you finish, include '[task:{t['id']}] done' "
                    "and a one-line summary."
                ),
                role="pm-agent",
            )
        dispatched.append(dict(t))
        in_progress_rooms.add(target_room)
        if on_dispatch:
            await on_dispatch(dict(t))
    return dispatched


async def next_and_dispatch(
    enqueue_message,
    room: str,
    on_dispatch: Callable[[dict], Any] | None = None,
) -> Optional[int]:
    dispatched = await dispatch_ready_tasks(
        enqueue_message, room, on_dispatch=on_dispatch
    )
    if not dispatched:
        return None
    return dispatched[0].get("id")


async def dispatch_task_by_id(
    enqueue_message,
    room: str,
    task_id: int,
    on_dispatch: Callable[[dict], Any] | None = None,
) -> None:
    row = get_task(task_id)
    if not row:
        return
    row_dict = dict(row)
    set_task_status(task_id, "in_progress")
    set_setting(room, "pm_active", "1")
    set_setting(room, "pm_active_task", str(task_id))
    target_room = row_dict.get("target_room") or "dev"
    await enqueue_message(
        target_room, f"[task:{task_id}] {row_dict['detail']}", role="pm-agent"
    )
    if target_room != "pm":
        await enqueue_message(
            target_room,
            f"Reminder: when you finish, include '[task:{task_id}] done'",
            role="pm-agent",
        )
    if on_dispatch:
        await on_dispatch(row_dict)


async def _final_summary_with_codex(
    checklist: str, room: str, provider: str
) -> Optional[str]:
    client = _get_pm_codex_client(provider)
    prompt = (
        "Summarize these tasks and outcomes in <= 120 words and include the "
        "checklist exactly as provided (do not add items):\n\n" + checklist
    )
    buf: List[str] = []
    try:
        async for evt in client.stream_chat(room=room, message=prompt):
            if evt.get("type") == "agent_message" and isinstance(evt.get("text"), str):
                buf.append(evt.get("text"))
            elif evt.get("type") == "error":
                return None
        text = ("".join(buf)).strip()
        return text or None
    except Exception:
        return None


async def final_summary(enqueue_message, room: str) -> None:
    tasks = list_tasks(room)
    total = len(tasks)
    done = [t for t in tasks if t["status"] == "done"]
    api_key = os.getenv("OPENAI_API_KEY")
    model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
    base_url = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    summary = None
    # Prefer Codex summary when PM provider is codex; else use OpenAI if present
    codex_pm_enabled = os.getenv("FEATURE_CODEX_PM", "0").strip().lower() in {
        "1",
        "true",
        "on",
    }
    provider = _provider_for_room(room)
    is_codex = provider.startswith("codex")
    if total > 0 and codex_pm_enabled and is_codex:
        checklist = "\n".join(
            [f"- [{'x' if t['status']=='done' else ' '}] {t['title']}" for t in tasks]
        )
        summary = await _final_summary_with_codex(checklist, room, provider)
    elif api_key and total > 0:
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
