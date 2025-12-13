from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import subprocess
import uuid
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Callable, List, Optional

import httpx

from .codex_cli import CodexCLIError, codex_mcp_list_entries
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
from .task_registry import TaskRegistryError, get_task_registry
from .workspaces import ensure_pm_workspace, link_repo_into_workspace

SCHEMA_MULTI = "multi-agent-v1"
logger = logging.getLogger(__name__)

_TASK_REGISTRY_MCP_READY = False
_TASK_REGISTRY_MCP_WARNED = False
_TASK_REGISTRY_MCP_LOCK = asyncio.Lock()


async def _ensure_task_registry_mcp_ready(
    enqueue_message,
    room: str,
    *,
    max_attempts: int | None = None,
    delay_seconds: float | None = None,
) -> bool:
    """Verify `codex mcp list` reports the task_registry server before dispatching.

    To avoid spamming Codex, the health probe is guarded by a lock and caches the
    positive result for the life of the process.
    """

    global _TASK_REGISTRY_MCP_READY, _TASK_REGISTRY_MCP_WARNED
    if _TASK_REGISTRY_MCP_READY:
        return True
    attempts = max(
        1, int(max_attempts or int(os.getenv("TASK_REGISTRY_MCP_HEALTH_ATTEMPTS", "5")))
    )
    delay = float(
        delay_seconds or float(os.getenv("TASK_REGISTRY_MCP_HEALTH_DELAY", "1.5"))
    )
    async with _TASK_REGISTRY_MCP_LOCK:
        if _TASK_REGISTRY_MCP_READY:
            return True
        for attempt in range(1, attempts + 1):
            try:
                entries = await codex_mcp_list_entries()
            except CodexCLIError as exc:
                message = f"MCP list failed: {exc}"
                logger.warning(
                    "task_registry MCP health check failed (%s/%s): %s",
                    attempt,
                    attempts,
                    exc,
                )
            else:
                ready = any(
                    (
                        (entry.get("name") or entry.get("id")) == "task_registry"
                        and entry.get("enabled", True)
                    )
                    for entry in entries
                )
                if ready:
                    _TASK_REGISTRY_MCP_READY = True
                    _TASK_REGISTRY_MCP_WARNED = False
                    return True
                message = "task_registry MCP server not advertised yet"
                logger.info(
                    "task_registry MCP not yet available (%s/%s)", attempt, attempts
                )
            if enqueue_message and not _TASK_REGISTRY_MCP_WARNED:
                await enqueue_message(
                    room,
                    (
                        "Task registry MCP server isn't ready. Waiting before "
                        "dispatching Run Spec tasks.\n"
                        f"Last check: {message}"
                    ),
                    role="system",
                )
                _TASK_REGISTRY_MCP_WARNED = True
            if attempt < attempts:
                await asyncio.sleep(delay)
        return False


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


def assert_dev_repo_scope(dev_room: str, target_repo: str | None) -> str:
    """
    Ensure PM operations stay within the DEV agent's repo.

    Returns the canonical DEV repo path; raises if missing/mismatched.

    NOTE: This does not change process CWD. Callers that execute shell commands
    should also set cwd to the returned path to avoid accidental cross-repo ops.
    """

    from .db import get_agent as _get_agent

    dev = _get_agent(dev_room)
    data = dev._mapping if dev is not None and hasattr(dev, "_mapping") else dev
    dev_path = _canonical_repo_path(data["path"] if data else None)
    if not dev_path:
        raise RuntimeError(f"DEV room '{dev_room}' has no configured repo path")
    canon_target = _canonical_repo_path(target_repo) if target_repo else None
    if canon_target and canon_target != dev_path:
        raise RuntimeError(
            f"Repo scope mismatch: DEV={dev_path}, requested={canon_target}"
        )
    return dev_path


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


def _registry_task_id(raw: Any) -> Optional[str]:
    try:
        if raw is None:
            return None
        return f"task:{int(raw)}"
    except Exception:
        return None


def _parse_depends(raw: Any) -> Optional[list[str]]:
    if not raw:
        return None
    try:
        if isinstance(raw, str):
            data = json.loads(raw)
        else:
            data = raw
        if isinstance(data, list):
            return [str(item) for item in data]
    except Exception:
        return None
    return None


def _registry_metadata_from_task(row: dict[str, Any]) -> dict[str, Any]:
    metadata: dict[str, Any] = {}
    for key in (
        "agent_label",
        "target_room",
        "target_path",
        "source_doc",
        "source_schema",
    ):
        value = row.get(key)
        if value:
            metadata[key] = value
    if row.get("block_seq") is not None:
        metadata["block_seq"] = row.get("block_seq")
    depends = _parse_depends(row.get("depends_on"))
    if depends:
        metadata["depends_on"] = depends
        # Record resolved DEV rooms (if any) for downstream copy/verify helpers.
        dev_rooms: list[str] = []
        for label in depends:
            ag = _resolve_agent_for_label(label)
            if ag and ag.get("room"):
                dev_rooms.append(str(ag["room"]))
        if dev_rooms:
            metadata["depends_on_rooms"] = dev_rooms
            metadata.setdefault("source_dev_room", dev_rooms[0])
    # For integration (PM-owned) tasks, surface a canonical review workspace path
    # so downstream follow-ups and auto-notifications have a stable target.
    try:
        if (row.get("target_room") or "").strip().lower() == "pm":
            task_id_val = row.get("id")
            if task_id_val is not None:
                metadata.setdefault("workspace_path", f"review/task:{task_id_val}")
    except Exception:
        pass
    return metadata


def _ensure_required_test_files(dev_path: Path, files: list[str]) -> list[str]:
    """Return a list of missing required test files under a DEV repo path."""

    missing: list[str] = []
    for rel in files:
        candidate = dev_path / rel
        if not candidate.exists():
            missing.append(rel)
    return missing


def _missing_required_tests_warning(missing: list[str]) -> str:
    return (
        "Missing required test files in DEV workspace: "
        + ", ".join(missing)
        + ". Ask DEV to add/restore them before running integration tests."
    )


def _preflight_required_tests(
    enqueue_message,
    room: str,
    dev_path: Path,
    required: list[str],
) -> bool:
    """
    Check for required test files before PM integration steps.

    Returns True if all files are present, False if missing (and notifies PM).
    """

    if os.getenv("SKIP_REQUIRED_TEST_CHECKS", "").strip().lower() in {
        "1",
        "true",
        "on",
        "yes",
    }:
        return True

    missing = _ensure_required_test_files(dev_path, required)
    if not missing:
        return True
    warning = _missing_required_tests_warning(missing)
    if enqueue_message:
        # Fire-and-forget; don't block dispatch flow.
        asyncio.create_task(enqueue_message(room, warning, role="pm-agent"))
    return False


def _missing_required_tests_warning(missing: list[str]) -> str:
    return (
        "Missing required test files in DEV workspace: "
        + ", ".join(missing)
        + ". Ask DEV to add/restore them before running integration tests."
    )


def _registry_seed_room(room: str) -> None:
    try:
        registry = get_task_registry()
    except Exception:
        return
    for task in list_tasks(room):
        task_dict = dict(task)
        task_id = _registry_task_id(task_dict.get("id"))
        if not task_id:
            continue
        metadata = _registry_metadata_from_task(task_dict)
        try:
            registry.create_or_update_task(
                task_id,
                title=task_dict.get("title"),
                detail=task_dict.get("detail"),
                spec_snippet=task_dict.get("detail"),
                source_doc=task_dict.get("source_doc"),
                ordinal=task_dict.get("seq"),
                created_by=room,
                metadata=metadata,
            )
        except TaskRegistryError as exc:
            logger.debug("registry upsert failed for %s: %s", task_id, exc)


def _registry_assign_task(row: dict[str, Any], room: str) -> None:
    task_id = _registry_task_id(row.get("id"))
    if not task_id:
        return
    dev_room = row.get("target_room") or "dev"
    summary = row.get("title") or row.get("detail") or f"Task {row.get('id')}"
    instructions = row.get("detail") or summary
    metadata = _registry_metadata_from_task(row)
    try:
        registry = get_task_registry()
        registry.assign_task(
            task_id=task_id,
            dev_room=dev_room,
            summary=summary,
            instructions=instructions,
            pm_room=room,
            assignee_label=row.get("agent_label"),
            title=row.get("title"),
            detail=row.get("detail"),
            spec_snippet=row.get("detail"),
            source_doc=row.get("source_doc"),
            ordinal=row.get("seq"),
            metadata=metadata,
        )
    except TaskRegistryError as exc:
        logger.debug("registry assign failed for %s: %s", task_id, exc)


def _structured_status_reminder(task_id: str) -> str:
    return (
        "Status updates must use the MCP tool `dev_task_update` (available in your "
        "tool list) with "
        f"task_id '{task_id}'. Send status 'in_progress' for heartbeats, "
        "'blocked' when waiting on PM, and 'ready_for_review' with summary + "
        "evidence once work is complete. If you receive a new assignment, stop "
        "the previous task immediately and switch to the new task_id. Legacy "
        "[task:N] tokens are fallback-only."
    )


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
    try:
        _registry_seed_room(room)
    except Exception:
        logger.debug("registry seed skipped for room %s", room)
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

    # For integration tasks that expect specific tests, verify DEV has them
    # before we proceed to assign/confirm; otherwise PM will spin on missing files.
    required_tests = ["tests/test_task_registry_mcp.py"]

    schema = get_setting(room, "pm_run_schema") or "legacy"
    dispatched: list[dict] = []

    if schema == SCHEMA_MULTI and pending:
        ready = await _ensure_task_registry_mcp_ready(enqueue_message, room)
        if not ready:
            logger.warning(
                "Deferring dispatch for room %s until task_registry MCP is ready",
                room,
            )
            return []
    if schema != SCHEMA_MULTI:
        t = pending[0]
        target_room = t.get("target_room") or "dev"
        # Check required tests presence in the DEV repo (best-effort)
        ag = get_agent(target_room)
        if ag:
            if hasattr(ag, "_mapping"):
                ag_data = dict(ag._mapping)
            elif isinstance(ag, Mapping):
                ag_data = ag
            else:
                ag_data = {
                    "room": ag[0] if len(ag) > 0 else None,
                    "kind": ag[1] if len(ag) > 1 else None,
                    "label": ag[2] if len(ag) > 2 else None,
                    "path": ag[3] if len(ag) > 3 else None,
                }
        else:
            ag_data = None
        dev_path = (
            Path(ag_data["path"]).expanduser().resolve()
            if ag_data and ag_data.get("path")
            else None
        )
        if dev_path:
            ok = _preflight_required_tests(
                enqueue_message,
                room,
                dev_path,
                required_tests,
            )
            if not ok:
                # Skip dispatch until DEV restores the files
                logger.warning(
                    "Skipping dispatch for %s: missing required test files %s",
                    target_room,
                    required_tests,
                )
                return []
        prev_active = get_setting(room, "pm_active_task")
        set_task_status(t["id"], "in_progress")
        set_setting(room, "pm_active", "1")
        set_setting(room, "pm_active_task", str(t["id"]))
        _registry_assign_task(t, room)
        task_ref = _registry_task_id(t.get("id")) or f"task:{t['id']}"
        detail_text = f"[task:{t['id']}] {t['detail']}"
        if prev_active and prev_active != str(t["id"]):
            detail_text = (
                f"[task:{prev_active}] is closed; stop work on it. "
                f"New assignment: {detail_text}"
            )
        await enqueue_message(target_room, detail_text, role="pm-agent")
        await enqueue_message(
            target_room,
            _structured_status_reminder(task_ref),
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
        prev_active = get_setting(room, "pm_active_task")
        set_task_status(t["id"], "in_progress")
        set_setting(room, "pm_active", "1")
        set_setting(room, "pm_active_task", str(t["id"]))
        _registry_assign_task(t, room)
        task_ref = _registry_task_id(t.get("id")) or f"task:{t['id']}"
        if target_room == "pm":
            depends = _parse_depends(t.get("depends_on"))
            source_dev = None
            if depends:
                for lbl in depends:
                    ag = _resolve_agent_for_label(lbl)
                    if ag and ag.get("room"):
                        source_dev = ag["room"]
                        break
            source_dev = source_dev or "dev"
            review_path = f"review/task:{t['id']}"
            integration_hint = (
                f"[task:{t['id']}] integration: {t['detail']}\n"
                f"- Default DEV source: {source_dev}\n"
                f"- Copy evidence from DEV with pm_copy_from_dev into {review_path}\n"
                "- Then pm_confirm_task (accepted or changes_requested) based on "
                "the checks in the task detail. Skip optional tests if deps are "
                "missing; do not stall waiting for installs."
            )
            await enqueue_message(room, integration_hint, role="pm-agent")
        else:
            detail_text = f"[task:{t['id']}] {t['detail']}"
            if prev_active and prev_active != str(t["id"]):
                detail_text = (
                    f"[task:{prev_active}] is closed; stop work on it. "
                    f"New assignment: {detail_text}"
                )
            await enqueue_message(target_room, detail_text, role="pm-agent")
            await enqueue_message(
                target_room,
                _structured_status_reminder(task_ref),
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
    prev_active = get_setting(room, "pm_active_task")
    set_task_status(task_id, "in_progress")
    set_setting(room, "pm_active", "1")
    set_setting(room, "pm_active_task", str(task_id))
    target_room = row_dict.get("target_room") or "dev"
    _registry_assign_task(row_dict, room)
    task_ref = _registry_task_id(task_id) or f"task:{task_id}"
    detail_text = f"[task:{task_id}] {row_dict['detail']}"
    if prev_active and prev_active != str(task_id) and target_room != "pm":
        detail_text = (
            f"[task:{prev_active}] is closed; stop work on it. "
            f"New assignment: {detail_text}"
        )
    await enqueue_message(target_room, detail_text, role="pm-agent")
    if target_room != "pm":
        await enqueue_message(
            target_room,
            _structured_status_reminder(task_ref),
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
