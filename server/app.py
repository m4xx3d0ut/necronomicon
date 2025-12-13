from __future__ import annotations

import asyncio
import base64
import json
import logging
import mimetypes
import os
import re
import shlex
import subprocess
import sys
import time
import uuid
from asyncio.subprocess import PIPE
from contextlib import asynccontextmanager, suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import (
    Any,
    AsyncIterator,
    Dict,
    Iterable,
    Mapping,
    Optional,
    Sequence,
    Tuple,
)

import httpx
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.middleware import Middleware
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, StreamingResponse
from starlette.routing import Route
from starlette.staticfiles import StaticFiles
from starlette.templating import Jinja2Templates

from .broker import broadcast
from .codex_cli import (
    CodexCLIError,
    codex_mcp_list_entries,
    task_registry_tools_list,
)
from .codex_client import get_codex_client, get_codex_local_client
from .codex_mcp import shutdown_codex_mcp_server
from .db import (
    _pm_workspace_path,
    add_event,
    add_message,
    clear_history,
    ensure_default_agents,
    ensure_dev_paths,
    get_agent,
    get_settings,
    init_db,
    list_tasks,
    recent_timeline,
    set_task_status,
    timeline_chunk,
    timeline_count,
    update_agent_path,
)
from .fs import (
    display_repo_path,
    get_repo_choice_for_value,
    get_repo_choices,
    get_repo_index,
    list_tree,
    read_snippet,
    safe_path,
)
from .pm_agent import PMAgent
from .pm_orchestrator import (
    SCHEMA_MULTI,
    _canonical_repo_path,
    _structured_status_reminder,
    assert_dev_repo_scope,
)
from .pm_orchestrator import dispatch_ready_tasks as pm_dispatch_ready
from .pm_orchestrator import final_summary as pm_final_summary
from .pm_orchestrator import next_and_dispatch as pm_next_and_dispatch
from .providers import get_provider_by_name
from .task_registry import TaskRegistryError, TaskState, get_task_registry
from .workspaces import (
    ensure_pm_workspace,
    get_pm_root,
    link_repo_into_workspace,
    slugify_workspace_name,
)

LOG_TRANSCRIPTS = os.getenv("LOG_TRANSCRIPTS", "0").strip().lower() in {
    "1",
    "true",
    "on",
    "yes",
}
TRANSCRIPTS_DIR = Path(os.getenv("TRANSCRIPTS_DIR", "agents/transcripts"))
if LOG_TRANSCRIPTS:
    TRANSCRIPTS_DIR.mkdir(parents=True, exist_ok=True)

LOG_EVENTS = os.getenv("LOG_EVENTS", "0").strip().lower() in {
    "1",
    "true",
    "on",
    "yes",
}
EVENTS_DIR = Path(os.getenv("EVENTS_DIR", "agents/events"))
if LOG_EVENTS:
    EVENTS_DIR.mkdir(parents=True, exist_ok=True)
init_db()
ensure_default_agents()
ensure_dev_paths(os.getenv("DEFAULT_DEV_CWD", "."))

# Optional: seed DEV agents from configured repo choices only (not discovered)
SEED_DEV_FROM_CONFIG = os.getenv("SEED_DEV_AGENTS_FROM_REPOS", "0").strip() in {
    "1",
    "true",
    "on",
    "yes",
}
if SEED_DEV_FROM_CONFIG:
    try:
        from .db import ensure_dev_agents_for_paths
        from .fs import get_configured_repo_paths

        _paths = [str(p) for p in get_configured_repo_paths()]
        ensure_dev_agents_for_paths([p for p in _paths if p])
    except Exception:
        # best-effort; ignore failures at startup
        pass


logger = logging.getLogger(__name__)
TASK_STREAM_ROOM = "_task_registry"
AUTO_REVIEW_DEBOUNCE_SEC = float(os.getenv("AUTO_REVIEW_DEBOUNCE_SEC", "6"))
STALE_DEV_HEARTBEAT_MIN = int(os.getenv("STALE_DEV_HEARTBEAT_MIN", "10"))
STALE_DEV_HEARTBEAT_CHECK_SEC = int(os.getenv("STALE_DEV_HEARTBEAT_CHECK_SEC", "60"))
_LAST_STALE_HEARTBEAT_CHECK: float = 0.0
RFR_RETRY_MIN = float(os.getenv("RFR_RETRY_MIN", "5"))
RFR_WATCH_INTERVAL_SEC = float(os.getenv("RFR_WATCH_INTERVAL_SEC", "60"))
_RFR_REVIEW_CACHE: dict[str, str] = {}
MIN_INSTRUCTION_CHARS = int(os.getenv("MIN_INSTRUCTION_CHARS", "40"))
_INSTRUCTION_GAP_PATTERNS = (
    "no concrete task requirements",
    "missing requirements",
    "need clarification before proceeding",
    "no requirements provided",
)
# Generic auto-check settings
AUTO_CHECK_MAX_FAIL_REASONS = 10


def _strip_or_none(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _int_or_none(value: Any) -> int | None:
    if value is None:
        return None
    try:
        text = str(value).strip()
        if not text:
            return None
        return int(text)
    except (ValueError, TypeError):
        return None


def _instructions_are_concrete(text: str) -> bool:
    """Heuristic: minimum length plus some structure keywords."""

    normalized = (text or "").strip()
    if len(normalized) < MIN_INSTRUCTION_CHARS:
        return False
    lower = normalized.lower()
    has_structure = any(token in normalized for token in ("-", "*", "\n", ":"))
    has_acceptance = "accept" in lower or "deliverable" in lower or "goal" in lower
    return has_structure or has_acceptance


def _instructions_template_hint() -> str:
    return (
        "Include Goal, Deliverable, Acceptance, Evidence, and explicit commands. "
        "Example:\n"
        "Goal: implement X\n"
        "Deliverable: updated file(s)\n"
        "Steps: 1) ... 2) ...\n"
        "Acceptance: tests pass, checklist\n"
        "Evidence: paths/logs to copy"
    )


def _pm_workspace_or_default() -> Path:
    pm_ws = _pm_workspace_path()
    if pm_ws:
        return Path(pm_ws).resolve()
    return Path(ensure_pm_workspace("pm", "PM Agent")).resolve()


def _parse_iso_ts(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except Exception:
        return None


def _serialize_task_payload(record, history=None) -> dict[str, Any]:
    payload = record.to_dict()
    if history is not None:
        payload["history"] = [entry.to_dict() for entry in history]
    return payload


def _registry_task_id(value: Any) -> str | None:
    try:
        if value is None:
            return None
        return f"task:{int(value)}"
    except Exception:
        return None


async def _auto_verify_task(task_payload: Mapping[str, Any]) -> None:
    """
    Auto-evaluate task checks defined in metadata.checks and confirm/return to DEV.
    """

    try:
        await _auto_verify_task_sync(task_payload)
    except Exception:
        # fail silently; auto-verify is best-effort
        return


async def _auto_verify_task_sync(task_payload: Mapping[str, Any]):
    """
    Non-suppressing variant used by tests; returns record after verification.
    """

    task_id = task_payload.get("task_id") or task_payload.get("task", {}).get("id")
    if not task_id:
        return None
    registry = get_task_registry()
    record = registry._record_for(task_id)  # type: ignore[attr-defined]
    meta = record.metadata or {}
    checks = meta.get("checks")
    workspace_rel = meta.get("workspace_path")
    if not checks or not workspace_rel:
        return record
    if not isinstance(checks, (list, tuple)):
        return record
    dev_room = record.assignee_room or meta.get("assignee_room") or "dev"
    dest_base = _pm_workspace_or_default() / workspace_rel
    sources = _collect_check_paths(checks)
    _copy_from_dev_paths(dev_room, sources, dest_base, overwrite=True)
    passed, failures, warnings = _evaluate_checks(dest_base, checks)
    detail_lines: list[str] = []
    if warnings:
        detail_lines.append("Warnings: " + "; ".join(warnings))
    if failures:
        detail_lines.append("Failures: " + "; ".join(failures))
    details = "\n".join(detail_lines) or None
    parent_task = (
        meta.get("parent_task")
        or meta.get("pm_test_parent")
        or meta.get("pm_test_parent_task")
    )
    if parent_task == task_id:
        parent_task = None
    if passed:
        record = registry.confirm_task(
            task_id=task_id,
            decision="accepted",
            notes=details or "Auto-verified checks passed",
            actor_room="pm",
            actor_kind="pm",
        )
    else:
        record = registry.confirm_task(
            task_id=task_id,
            decision="changes_requested",
            notes=details or "Auto-verify failed; see checks.",
            actor_room="pm",
            actor_kind="pm",
        )
    history = registry.list_updates(task_id, limit=5)
    await _publish_task_registry_event(
        "confirmed", _serialize_task_payload(record, history=history)
    )
    if passed:
        await _notify_room(
            record.assignee_room or "dev",
            f"{task_id} auto-accepted (checks passed).",
        )
        await _notify_room("pm", f"{task_id} auto-accepted (checks passed).")
    else:
        await _notify_room(
            record.assignee_room or "dev",
            f"{task_id} needs changes: {'; '.join(failures)}",
        )
        await _notify_room(
            "pm",
            f"{task_id} auto-verify failed: {'; '.join(failures)}",
        )
    # If this task is a follow-up, attempt to re-verify its parent inline so the
    # chain can complete without manual PM intervention.
    if passed and parent_task:
        try:
            await _auto_verify_task_sync({"task_id": parent_task})
        except Exception:
            # best-effort; parent can still be reviewed manually
            pass
    return record


async def _auto_accept_if_checks_pass(task_id: str):
    """
    Opportunistically accept tasks with metadata.checks even when the DEV
    forgot to send a ready_for_review update. This prevents integration
    loops from hanging in_progress forever when the repo already satisfies
    the required checks.
    """

    registry = get_task_registry()
    try:
        record = registry._record_for(task_id)  # type: ignore[attr-defined]
    except Exception:
        return None
    if record.state == TaskState.DONE:
        return record
    meta = record.metadata or {}
    checks = meta.get("checks")
    workspace_rel = meta.get("workspace_path")
    if not checks or not workspace_rel or not isinstance(checks, (list, tuple)):
        return record

    try:
        dev_room = meta.get("source_dev_room") or record.assignee_room or "dev"
        dest_base = _pm_workspace_or_default() / workspace_rel
        sources = _collect_check_paths(checks)
        _copy_from_dev_paths(dev_room, sources, dest_base, overwrite=True)
        passed, failures, _warnings = _evaluate_checks(dest_base, checks)
    except Exception:
        # Non-fatal: just leave the task as-is
        return record

    if not passed:
        return record

    # Accept the task even if it never reached READY_FOR_REVIEW
    record = registry.confirm_task(
        task_id=task_id,
        decision="accepted",
        notes="Auto-accepted: checks pass; no ready_for_review heartbeat received.",
        actor_room="pm",
        actor_kind="pm",
    )
    history = registry.list_updates(task_id, limit=5)
    await _publish_task_registry_event(
        "confirmed", _serialize_task_payload(record, history=history)
    )
    try:
        await _notify_room(
            record.assignee_room or "dev",
            f"{task_id} auto-accepted (checks passed without DEV heartbeat).",
        )
    except Exception:
        pass
    try:
        await _notify_room("pm", f"{task_id} auto-accepted after passive checks.")
    except Exception:
        pass

    # If this task was a follow-up, opportunistically retry the parent as well.
    parent_task = (
        meta.get("parent_task")
        or meta.get("pm_test_parent")
        or meta.get("pm_test_parent_task")
    )
    if parent_task and parent_task != task_id:
        try:
            await _auto_accept_if_checks_pass(parent_task)
        except Exception:
            pass
    return record


async def _maybe_dispatch_pm_tasks(registry) -> None:
    """
    When all non-PM tasks are resolved, kick off pending PM verification tasks
    instead of auto-closing them.
    """

    try:
        open_non_pm = registry.list_tasks(
            states=[
                TaskState.PENDING,
                TaskState.IN_PROGRESS,
                TaskState.BLOCKED,
                TaskState.READY_FOR_REVIEW,
            ],
            assignee_room=None,
            limit=200,
        )
        open_non_pm = [
            t for t in open_non_pm if (t.assignee_room or "").lower() != "pm"
        ]
        if open_non_pm:
            return
        pm_tasks = registry.list_tasks(
            states=[TaskState.PENDING, TaskState.IN_PROGRESS, TaskState.BLOCKED],
            assignee_room="pm",
            limit=50,
        )
        if not pm_tasks:
            return
        await pm_dispatch_ready(_enqueue_message, "pm", on_dispatch=_on_task_dispatch)
    except Exception:
        return


def _active_task_ids_for_dev(dev_room: str) -> list[str]:
    try:
        reg = get_task_registry()
        tasks = reg.list_tasks(
            states=[
                TaskState.IN_PROGRESS,
                TaskState.BLOCKED,
                TaskState.READY_FOR_REVIEW,
            ],
            assignee_room=dev_room,
        )
        return [t.task_id for t in tasks]
    except Exception:
        return []


async def _flag_missing_requirements(
    task_id: str,
    *,
    summary: str,
    details: str | None,
    record,
) -> None:
    """
    Mark a task as needing clearer requirements and nudge PM+DEV with a template.
    """

    try:
        reg = get_task_registry()
        reg.create_or_update_task(
            task_id,
            metadata={**(record.metadata or {}), "needs_instructions": True},
        )
    except Exception:
        pass
    hint = _instructions_template_hint()
    pm_msg = (
        f"{task_id} blocked: DEV reports missing requirements. "
        "Please resend via pm_assign_task with concrete Goal/Deliverable/Acceptance. "
        f"DEV summary: {summary}"
    )
    if details:
        pm_msg += f" | details: {details}"
    try:
        await _notify_room("pm", pm_msg)
    except Exception:
        pass
    try:
        await _notify_room(
            record.assignee_room or "dev",
            (
                f"{task_id} flagged as missing requirements. "
                "PM has been asked to resend clearer instructions. "
                f"Template:\n{hint}"
            ),
        )
    except Exception:
        pass
    # Ensure the PM loop is not paused so a clarification can be issued.
    try:
        from .db import set_setting as _set_setting

        _set_setting("pm", "pm_block_agent", "0")
    except Exception:
        pass


def _collect_check_paths(checks: Sequence[Mapping[str, Any]]) -> list[str]:
    paths: list[str] = []
    for check in checks:
        path = _strip_or_none(check.get("path"))
        if path:
            paths.append(path.lstrip("/").lstrip("./"))
    return list(dict.fromkeys(paths))


def _copy_from_dev_paths(
    dev_room: str, sources: Sequence[str], dest_base: Path, overwrite: bool = True
) -> list[dict[str, str]]:
    """
    Copy a set of files/dirs from the DEV workspace to the PM workspace.
    Mirrors api_copy_from_dev but supports batch use for auto-checks.
    """

    if not sources:
        return []
    try:
        from .db import get_agent as _get_agent

        agent_row = _get_agent(dev_room)
        if agent_row is None:
            raise TaskRegistryError(f"Unknown dev agent '{dev_room}'")
        if hasattr(agent_row, "_mapping"):
            agent = agent_row._mapping
        elif isinstance(agent_row, Mapping):
            agent = agent_row
        else:
            agent = None
    except Exception as exc:  # pragma: no cover - defensive
        raise TaskRegistryError(str(exc))
    if not agent or not agent.get("path"):
        raise TaskRegistryError(f"Unknown dev agent '{dev_room}'")
    dev_base = Path(agent["path"]).expanduser().resolve()
    assert_dev_repo_scope(dev_room, str(dev_base))

    pm_workspace = _pm_workspace_or_default()
    results: list[dict[str, str]] = []
    for src_rel in sources:
        source = src_rel
        parts = source.split("/")
        if len(parts) >= 3 and parts[0] == "repos":
            source = "/".join(parts[2:])
        src_path = (dev_base / source).resolve()
        if not str(src_path).startswith(str(dev_base)):
            raise TaskRegistryError("source_path escapes dev workspace")
        dest_path = (dest_base / source).resolve()
        if not str(dest_path).startswith(str(pm_workspace)):
            raise TaskRegistryError("dest_path escapes PM workspace")
        import shutil

        dest_path.parent.mkdir(parents=True, exist_ok=True)
        if src_path.is_dir():
            if dest_path.exists() and not overwrite:
                raise FileExistsError("destination exists")
            shutil.copytree(src_path, dest_path, dirs_exist_ok=True)
            results.append(
                {
                    "copied": "directory",
                    "source": str(src_path),
                    "destination": str(dest_path),
                }
            )
            continue
        target = dest_path if not dest_path.is_dir() else dest_path / src_path.name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_path, target)
        results.append(
            {
                "copied": "file",
                "source": str(src_path),
                "destination": str(target),
            }
        )
    return results


def _evaluate_checks(
    base: Path, checks: Sequence[Mapping[str, Any]]
) -> tuple[bool, list[str], list[str]]:
    failures: list[str] = []
    warnings: list[str] = []

    for check in checks:
        ctype = _strip_or_none(check.get("type")) or ""
        path = _strip_or_none(check.get("path"))
        if (
            ctype in {"file_contains", "todo_unchecked_exact", "file_exists"}
            and not path
        ):
            failures.append("check missing path")
            continue
        if ctype == "file_exists":
            target = base / path  # type: ignore[arg-type]
            if not target.exists():
                failures.append(f"{path} missing")
        elif ctype == "file_contains":
            target = base / path  # type: ignore[arg-type]
            pattern = check.get("pattern") or ""
            if not target.exists():
                failures.append(f"{path} missing for file_contains")
                continue
            text = target.read_text(encoding="utf-8", errors="ignore")
            if str(pattern) not in text:
                failures.append(f"{path} missing pattern '{pattern}'")
        elif ctype == "todo_unchecked_exact":
            target = base / path  # type: ignore[arg-type]
            expect = int(check.get("count") or 1)
            if not target.exists():
                failures.append(f"{path} missing for todo check")
                continue
            content = target.read_text(encoding="utf-8", errors="ignore").splitlines()
            unchecked = [ln for ln in content if "[ ]" in ln]
            checked = [ln for ln in content if "[x]" in ln.lower()]
            if len(unchecked) != expect or checked:
                failures.append(
                    f"{path} expected {expect} unchecked items and 0 checked; "
                    f"got unchecked={len(unchecked)}, checked={len(checked)}"
                )
        elif ctype == "optional_cmd":
            cmd = _strip_or_none(check.get("cmd"))
            if not cmd:
                warnings.append("optional_cmd missing cmd")
                continue
            try:
                import subprocess

                result = subprocess.run(
                    cmd,
                    shell=True,
                    cwd=base,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    timeout=int(check.get("timeout_sec") or 60),
                    check=False,
                )
                if result.returncode != 0:
                    warnings.append(
                        f"optional_cmd failed (rc={result.returncode}): {cmd}"
                    )
            except FileNotFoundError:
                warnings.append(f"optional_cmd skipped (tool missing): {cmd}")
            except Exception as exc:  # pragma: no cover - defensive
                warnings.append(f"optional_cmd error: {exc}")
        else:
            warnings.append(f"unknown check type '{ctype}'")

    passed = not failures
    if len(failures) > AUTO_CHECK_MAX_FAIL_REASONS:
        failures = failures[:AUTO_CHECK_MAX_FAIL_REASONS]
    return passed, failures, warnings


async def _ensure_git_safe_directory(repo_path: Path) -> None:
    """
    Add both the literal path and its resolved target to git.safe.directory so
    git status can run even when the workspace is symlinked or mounted.
    """

    candidates: set[str] = set()
    try:
        candidates.add(str(repo_path))
        candidates.add(str(repo_path.resolve()))
    except Exception:
        candidates.add(str(repo_path))

    for candidate in candidates:
        if not candidate:
            continue

        def _git_check() -> subprocess.CompletedProcess[str]:
            return subprocess.run(
                ["git", "config", "--global", "--get", "safe.directory", candidate],
                check=False,
                capture_output=True,
                text=True,
            )

        def _git_add() -> subprocess.CompletedProcess[str]:
            return subprocess.run(
                ["git", "config", "--global", "--add", "safe.directory", candidate],
                check=False,
                capture_output=True,
                text=True,
            )

        try:
            checked = await run_in_threadpool(_git_check)
            if checked.returncode == 0:
                continue
            await run_in_threadpool(_git_add)
        except FileNotFoundError:
            # git not installed; nothing we can do.
            return
        except Exception:
            # best-effort; continue with other candidates
            continue


async def _infer_workspace_paths_from_git(repo_path: Path) -> list[str]:
    """
    Best-effort inference of changed paths when DEV forgot to include
    workspace_path evidence. Returns a list of relative paths.
    """

    try:
        await _ensure_git_safe_directory(repo_path)
    except Exception:
        # keep going; git may still succeed
        pass

    def _git_status() -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", "-C", str(repo_path), "status", "--porcelain"],
            check=False,
            capture_output=True,
            text=True,
        )

    try:
        result = await run_in_threadpool(_git_status)
    except FileNotFoundError:
        return []
    except Exception:
        return []

    if result.returncode != 0 or not result.stdout:
        return []

    paths: list[str] = []
    for line in result.stdout.splitlines():
        if not line or len(line) < 4:
            continue
        entry = line[3:].strip()
        if " -> " in entry:
            entry = entry.split(" -> ", 1)[-1].strip()
        if entry:
            paths.append(entry)

    # Deduplicate while preserving order.
    seen: set[str] = set()
    unique_paths = []
    for p in paths:
        if p not in seen:
            unique_paths.append(p)
            seen.add(p)

    return unique_paths


async def _notify_room(room_name: str, text: str) -> None:
    """Send a lightweight event to a room; failures are ignored."""
    try:
        await _publish_event(
            room_name,
            {
                "type": "log",
                "text": text,
            },
        )
    except Exception:
        pass


async def _log_pm(msg: str) -> None:
    await _notify_room("pm", msg)


async def _auto_pm_confirm(task_id: str, decision: str, notes: str | None) -> None:
    """Confirm a task and broadcast the event (best-effort, non-blocking)."""
    try:
        registry = get_task_registry()
        record = registry.confirm_task(
            task_id=task_id, decision=decision, notes=notes, actor_room="pm"
        )
        history = registry.list_updates(task_id, limit=5)
        payload = _serialize_task_payload(record, history=history)
        await _publish_task_registry_event("confirmed", payload)
        if decision == "accepted":
            await _maybe_dispatch_pm_tasks(registry)
        if task_id.startswith("task:"):
            raw_num = task_id.split("task:", 1)[1]
            if raw_num.isdigit():
                from .db import set_task_status

                set_task_status(
                    int(raw_num),
                    "done" if decision == "accepted" else "in_progress",
                )
                # Clear active flags so the PM loop will advance.
                try:
                    from .db import set_setting as _set_setting

                    _set_setting("pm", "pm_active_task", "")
                    _set_setting("pm", "pm_active", "0")
                except Exception:
                    pass
        # If a follow-up was accepted, prompt PM to retest the parent integration task.
        if decision == "accepted":
            await _maybe_retest_parent_after_followup(record)
            # Immediately dispatch the next pending task (fallback if PM loop
            # isn’t already active). Best-effort; failures are ignored.
            try:
                await pm_next_and_dispatch(
                    _enqueue_message, "pm", on_dispatch=_on_task_dispatch
                )
            except Exception:
                # Set a flag so the PM loop can pick this up on the next tick.
                try:
                    from .db import set_setting as _set_setting

                    _set_setting("pm", "pm_dispatch_pending", "1")
                except Exception:
                    pass
        await _log_pm(
            f"PM confirm {decision} for {task_id}" + (f": {notes}" if notes else "")
        )
    except Exception:
        pass


async def _maybe_retest_parent_after_followup(record) -> None:
    """
    When a follow-up DEV task is accepted, ask the PM agent to re-run the
    integration checks on the parent task so it doesn't stall in in_progress.
    """

    meta = record.metadata or {}
    parent = meta.get("pm_test_parent")
    if not parent:
        return
    try:
        reg = get_task_registry()
        parent_rec = reg._record_for(parent)  # type: ignore[attr-defined]
    except Exception:
        return
    if parent_rec.state != TaskState.IN_PROGRESS:
        return
    # If PM agent was blocked earlier, unblock so it can act on the parent.
    try:
        from .db import get_setting as _get_setting
        from .db import set_setting as _set_setting

        if _get_setting("pm", "pm_block_agent") == "1":
            _set_setting("pm", "pm_block_agent", "0")
    except Exception:
        pass
    try:
        await _enqueue_message(
            "pm",
            (
                f"[auto] Follow-up {record.task_id} accepted; "
                f"re-run integration checks for {parent}."
            ),
            role="pm-agent",
        )
        # Nudge with a simple integration reminder; PM script will pick the task.
        if parent.startswith("task:"):
            parent_num = parent.split("task:", 1)[1]
            await _enqueue_message(
                "pm",
                f"[task:{parent_num}] integration: retry after follow-up acceptance",
                role="pm-agent",
            )
    except Exception:
        pass


async def _auto_pm_review(task_payload: dict[str, Any]) -> None:
    """
    Automatic PM review on ready_for_review:
    - Copy workspace_path evidence from DEV into PM review/<task_id>/.
    - If copies succeed, pm_confirm_task(accepted); otherwise changes_requested.
    """

    await _log_pm(f"Auto-review start for {task_payload.get('task_id')}")

    task_id = task_payload.get("task_id") or task_payload.get("id")
    if not task_id:
        return
    # Avoid multiple concurrent auto-reviews for the same task.
    if "_AUTO_REVIEW_IN_FLIGHT" not in globals():
        globals()["_AUTO_REVIEW_IN_FLIGHT"] = set()
    if "_AUTO_REVIEW_LOCK" not in globals():
        globals()["_AUTO_REVIEW_LOCK"] = asyncio.Lock()

    lock = globals()["_AUTO_REVIEW_LOCK"]
    async with lock:
        in_flight: set[str] = globals()["_AUTO_REVIEW_IN_FLIGHT"]
        if task_id in in_flight:
            return
        in_flight.add(task_id)
    try:
        reg = get_task_registry()
        record = reg._record_for(task_id)  # type: ignore[attr-defined]
        if record.assignee_room == "pm":
            return  # PM-owned tasks do not auto-review themselves
        if record.state != TaskState.READY_FOR_REVIEW:
            return  # already handled
        initial_ts = getattr(record, "last_update_ts", None) or record.updated_ts
        dev_room = record.assignee_room or "dev"
        # Debounce to allow late DEV updates before auto-accept.
        await asyncio.sleep(max(0.0, AUTO_REVIEW_DEBOUNCE_SEC))
        record = reg._record_for(task_id)  # type: ignore[attr-defined]
        current_ts = getattr(record, "last_update_ts", None) or record.updated_ts
        if record.state != TaskState.READY_FOR_REVIEW or current_ts != initial_ts:
            await _notify_room(
                "pm",
                (
                    f"Auto-review skipped for {task_id}: state changed or "
                    "newer update detected."
                ),
            )
            return  # state changed; skip auto-review
        if not task_payload.get("history") and not task_payload.get("updates"):
            await _notify_room(
                "pm",
                f"Auto-review for {task_id} skipped: no history/updates present.",
            )
            return
    except Exception:
        await _log_pm(f"Auto-review skipped for {task_id}: exception during guard")
        return
    finally:
        async with lock:
            globals()["_AUTO_REVIEW_IN_FLIGHT"].discard(task_id)

    pm_ws = _pm_workspace_path()
    if not pm_ws:
        try:
            pm_ws = Path(ensure_pm_workspace("pm", "PM Agent")).resolve()
        except Exception:
            pm_ws = None
    if pm_ws is None:
        await _notify_room(
            "pm",
            f"Auto-review for {task_id} skipped: PM workspace unavailable.",
        )
        return
    # Repo scope guard: ensure PM operates on the DEV repo, not a fallback.
    try:
        assert_dev_repo_scope(record.assignee_room or "dev", None)
    except Exception as exc:
        await _notify_room("pm", f"Auto-review skipped for {task_id}: {exc}")
        return

    evidence = task_payload.get("history", []) or task_payload.get("updates") or []
    # Pull evidence from latest update if not already included
    if not evidence and isinstance(task_payload, dict):
        ev = task_payload.get("evidence")
        if isinstance(ev, list):
            evidence = [{"evidence": ev}]

    paths: list[str] = []
    # Flatten evidence entries
    latest_entries = task_payload.get("history") or []
    if latest_entries:
        latest = latest_entries[-1]
        ev = latest.get("evidence") if isinstance(latest, dict) else None
    else:
        ev = task_payload.get("evidence")
    if isinstance(ev, list):
        for item in ev:
            if isinstance(item, dict) and item.get("type") == "workspace_path":
                content = str(item.get("content") or "").strip()
                if content:
                    paths.append(content)

    # Resolve the DEV workspace path before any git-status inference so the
    # fallback can actually run. Previously this was done later, which left
    # dev_path undefined during the inference check.
    try:
        dev_agent = get_agent(dev_room)  # type: ignore[attr-defined]
        dev_path = (
            _canonical_repo_path(Path(dev_agent["path"]).resolve())
            if dev_agent
            else None
        )
    except Exception:
        dev_path = None

    # Fallback: infer changed files via git status if evidence is missing.
    if not paths and dev_path:
        inferred = await _infer_workspace_paths_from_git(dev_path)
        if inferred:
            paths = inferred
            await _notify_room(
                "pm",
                (
                    f"Auto-review: no workspace_path evidence supplied for {task_id}; "
                    f"inferred from git status: {', '.join(paths[:5])}"
                    f"{'…' if len(paths) > 5 else ''}"
                ),
            )

    if not paths:
        await _notify_room(
            "pm",
            f"Auto-review for {task_id} skipped: no workspace_path evidence.",
        )
        return

    dest_root = Path(pm_ws) / "review" / task_id
    copied_ok = False
    errors: list[str] = []

    for rel in paths:
        if not dev_path:
            errors.append(f"Cannot resolve dev room '{dev_room}'")
            continue
        try:
            src_base = Path(dev_path).resolve()
            src = (src_base / rel).resolve()
            if not str(src).startswith(str(src_base)):
                errors.append(f"{rel}: source escapes dev workspace")
                continue
            dest = (dest_root / rel).resolve()
            dest.parent.mkdir(parents=True, exist_ok=True)
            if src.is_dir():
                import shutil

                shutil.copytree(src, dest, dirs_exist_ok=True)
            else:
                import shutil

                shutil.copy2(src, dest)
            copied_ok = True
        except FileNotFoundError:
            errors.append(f"{rel}: missing in dev workspace")
        except Exception as exc:
            errors.append(f"{rel}: {exc}")

    if not copied_ok:
        note = "Auto-review: failed to copy evidence paths. " + "; ".join(
            errors[:3] or ["no valid paths"]
        )
        await _notify_room("pm", note)
        await _auto_pm_confirm(task_id, "changes_requested", note)
        await _log_pm(f"Auto-review failed for {task_id}: {note}")
        return

    await _notify_room(
        "pm",
        f"Auto-review copied evidence for {task_id} to {dest_root}. "
        "Proceeding to accept.",
    )
    await _log_pm(f"Auto-review accepting {task_id}")
    await _auto_pm_confirm(task_id, "accepted", "Auto-review copy succeeded.")


async def _nudge_dev_after_assign(
    task_id: str,
    dev_room: str,
    instructions: str,
    *,
    assigned_ts: str | None = None,
    reminders: int = 3,
    delay_seconds: int = 20,
) -> None:
    """
    Send the initial assignment plus limited reminders until DEV posts an update.

    Stops as soon as the latest update comes from a non-PM actor or the task
    reaches ready_for_review/done. Best-effort; failures are ignored.
    """

    def _started_by_dev() -> bool:
        try:
            reg = get_task_registry()
            rec = reg._record_for(task_id)  # type: ignore[attr-defined]
        except Exception:
            return True  # fail closed to avoid spamming
        actor = (rec.last_update_actor or "").strip().lower()
        state = (rec.state or "").strip().lower()
        if actor and actor != "pm":
            return True
        if state in {TaskState.DONE, TaskState.READY_FOR_REVIEW}:
            return True
        # If PM only has updates, keep nudging.
        return False

    # If DEV already touched the task after assignment, skip nudging.
    if _started_by_dev():
        return

    open_ids = _active_task_ids_for_dev(dev_room)
    open_note = (
        "" if not open_ids else f"Current open tasks for you: {', '.join(open_ids)}. "
    )
    base_msg = (
        f"STOP prior tasks. Current assignment is task:{task_id}.\n\n"
        f"{instructions}\n\n"
        f"{open_note}"
        "Send dev_task_update with status='in_progress' when you start, and "
        "status='ready_for_review' with evidence type='workspace_path' for "
        "files/dirs to copy."
    )
    try:
        await _enqueue_message(dev_room, base_msg, role="pm-agent")
    except Exception:
        return  # best-effort; do not loop if first send fails

    for attempt in range(reminders):
        await asyncio.sleep(max(1, delay_seconds))
        if _started_by_dev():
            return
        suffix = (
            "If you cannot proceed, reply STOP and state the blocker."
            if attempt == reminders - 1
            else "Please begin and send dev_task_update now."
        )
        try:
            await _enqueue_message(
                dev_room,
                f"[task:{task_id}] Reminder {attempt + 1}/{reminders}: {suffix}",
                role="pm-agent",
            )
        except Exception:
            return  # stop on failure to avoid runaway retries


def _registry_record_update(
    task_id: Any,
    *,
    status: str,
    summary: str,
    details: str | None = None,
    actor_room: str = "pm",
    actor_kind: str = "pm",
    evidence: list[dict[str, Any]] | None = None,
) -> None:
    task_ref = _registry_task_id(task_id)
    if not task_ref:
        return
    try:
        registry = get_task_registry()
        registry.record_update(
            task_id=task_ref,
            status=status,
            summary=summary or status,
            details=details,
            actor_room=actor_room,
            actor_kind=actor_kind,
            evidence=evidence,
        )
    except TaskRegistryError as exc:
        logger.debug("registry record_update failed for %s: %s", task_ref, exc)


def _registry_confirm_task(
    task_id: Any,
    *,
    decision: str = "accepted",
    notes: str | None = None,
    actor_room: str = "pm",
    actor_kind: str = "pm",
) -> None:
    task_ref = _registry_task_id(task_id)
    if not task_ref:
        return
    try:
        registry = get_task_registry()
        registry.confirm_task(
            task_id=task_ref,
            decision=decision,
            notes=notes,
            actor_room=actor_room,
            actor_kind=actor_kind,
        )
    except TaskRegistryError as exc:
        logger.debug("registry confirm failed for %s: %s", task_ref, exc)


def _registry_handle_legacy_done(task_id: Any, message: str | None) -> None:
    summary = "Legacy [task:N] done token received"
    details = (message or "").strip() or None
    _registry_record_update(
        task_id,
        status="ready_for_review",
        summary=summary,
        details=details,
        actor_room="dev",
        actor_kind="dev",
    )
    _registry_confirm_task(
        task_id,
        decision="accepted",
        notes="Auto-confirmed from legacy done token",
    )


def _ensure_codex_home() -> None:
    if os.getenv("CODEX_HOME"):
        return
    pm_root = get_pm_root()
    os.environ["CODEX_HOME"] = str(pm_root)


_ensure_codex_home()


def _ensure_codex_auth_env() -> None:
    """Align auth.json path with CODEX_HOME without writing config files."""

    codex_home = Path(os.getenv("CODEX_HOME", get_pm_root()))
    codex_home.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("CODEX_AUTH_JSON", str(codex_home / "auth.json"))


_ensure_codex_auth_env()

PREVIEW_TEXT_MAX_BYTES = int(os.getenv("PREVIEW_TEXT_MAX_BYTES", "65536"))
PREVIEW_IMAGE_MAX_BYTES = int(os.getenv("PREVIEW_IMAGE_MAX_BYTES", "2097152"))
PREVIEW_CHUNK_SIZE = int(os.getenv("PREVIEW_CHUNK_SIZE", "4096"))


def _agents_md_template(kind: str, room: str, base: Path) -> str:
    ts = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    role = (kind or "dev").upper()
    base_str = str(base)
    return (
        "# AGENTS.md\n\n"
        f"Created for {role} room `{room}` at {ts}.\n\n"
        f"Project root: `{base_str}`\n\n"
        "## How To Work With Codex\n"
        "- Keep patches small, focused, and reversible.\n"
        "- Use repository utilities over ad-hoc scripts.\n"
        "- Reference file paths explicitly in notes and patches.\n"
        "- Wrap long lines in discussions (aim <100 chars).\n\n"
        "## Build, Test, Dev\n"
        "- Prefer `make dev`, `make test`, `make fmt`, `make lint`, `make build`.\n"
        "- If no Makefile yet:\n"
        "  - Backend: `python -m uvicorn server.app:app --reload`.\n"
        "  - Web: in `web/` run `npm ci && npm run dev`.\n\n"
        "## Style & Conventions\n"
        "- Python: Black (88), Ruff; 4-space indent; snake_case.\n"
        "- TS/JS: Prettier + ESLint; 2 spaces; kebab-case filenames.\n"
        "- HTMX: keep `hx-*` near triggers; partials under "
        "`web/templates/partials/`.\n\n"
        "## Testing\n"
        "- Backend: `pytest` under `tests/server/` with `test_*.py`.\n"
        "- Web: `vitest`/`jest` under `tests/web/` with `*.test.ts`.\n"
        "- Target 70%+ coverage on changed lines; include SSE/HTMX flows "
        "where feasible.\n\n"
        "## Security & Config\n"
        "- Use `.env` (never commit secrets). Common: "
        "`OPENAI_API_KEY`, `GOOGLE_API_KEY`,\n"
        "  `VLLM_BASE_URL`, `SSE_ALLOWED_ORIGINS`.\n"
        "- MCP connection JSON under `config/mcp/`; avoid secrets in repo.\n"
        "- Validate CORS/SSE headers; sanitize user input and file paths.\n\n"
        "## Notes\n"
        "- This file guides Codex (the agentic coding interface).\n"
        "- The scope of this file is the directory tree rooted here.\n"
    )


def create_agents_md_for_room(
    room: str,
    *,
    target: str | None = None,
    path: str | None = None,
    force: bool = False,
) -> tuple[Path | None, bool, str]:
    """Create AGENTS.md for the given room.

    Returns (path, created, message). If created is False, message explains why.
    """
    from .db import get_agent as _get_agent

    agent = _get_agent(room)
    if not agent:
        return None, False, "agent not found"
    if hasattr(agent, "_mapping"):
        data = agent._mapping  # SQLAlchemy RowMapping
    elif isinstance(agent, Mapping):
        data = agent
    else:
        data = {
            "room": agent[0] if len(agent) > 0 else None,
            "kind": agent[1] if len(agent) > 1 else None,
            "label": agent[2] if len(agent) > 2 else None,
            "path": agent[3] if len(agent) > 3 else None,
        }
    kind_val = data.get("kind")
    kind = kind_val or ("pm" if room.startswith("pm") else "dev")
    target_kind = (target or kind).strip().lower()

    base_path: Path | None = None
    if path:
        try:
            base_path = safe_path(path)
        except Exception as exc:
            return None, False, f"invalid path: {exc}"
    elif target_kind == "pm":
        ws = _pm_workspace_for_room(room)
        if not ws:
            try:
                agent_label = data.get("label")
                new_ws = ensure_pm_workspace(room, agent_label)
                update_agent_path(room, new_ws)
                ws = Path(new_ws)
            except Exception:
                ws = None
        base_path = ws
    else:
        # dev target (default): use the agent's working path
        raw = data.get("path")
        resolved = _resolve_agent_path(raw) if raw else None
        base_path = Path(resolved).expanduser().resolve() if resolved else None

    if not base_path:
        return None, False, "workspace path unavailable"

    agents_md = base_path / "AGENTS.md"
    if agents_md.exists() and not force:
        return agents_md, False, "AGENTS.md already exists; use force to overwrite"
    try:
        agents_md.write_text(
            _agents_md_template(target_kind, room, base_path), encoding="utf-8"
        )
        return agents_md, True, "AGENTS.md created"
    except Exception as exc:
        return None, False, f"write failed: {exc}"


SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}
_CODEX_LOGIN_LOCK = asyncio.Lock()
_FANOUT_RE = re.compile(r"^([A-Z0-9_-]+):\s+(.*)$")
_CANCEL_FLAGS: dict[str, asyncio.Event] = {}
_ACTIVE_STREAMS: Dict[str, Dict[str, str]] = {}


def _track_active_stream(
    room: str, *, request_id: str | None = None, thread_id: str | None = None
) -> None:
    if not request_id and not thread_id:
        return
    state = _ACTIVE_STREAMS.get(room)
    if state is None:
        state = {}
        _ACTIVE_STREAMS[room] = state
    if request_id:
        state["request_id"] = request_id
    if thread_id:
        state["thread_id"] = thread_id


def _active_stream_ids(room: str) -> tuple[Optional[str], Optional[str]]:
    state = _ACTIVE_STREAMS.get(room)
    if not state:
        return None, None
    return state.get("thread_id"), state.get("request_id")


def _clear_active_stream(room: str) -> None:
    _ACTIVE_STREAMS.pop(room, None)


def _cancel_event_for(room: str) -> asyncio.Event:
    ev = _CANCEL_FLAGS.get(room)
    if ev is None:
        ev = asyncio.Event()
        _CANCEL_FLAGS[room] = ev
    return ev


async def _cancel_stream_for_room(room: str) -> None:
    cancel_ev = _cancel_event_for(room)
    cancel_ev.set()
    from .db import get_setting as _get_setting

    provider = _normalize_provider(_get_setting(room, "provider"))
    use_codex_api = provider == "codex-api"
    thread_key = "codex_thread_id" if use_codex_api else "codex_local_thread_id"
    thread_id = _get_setting(room, thread_key)
    request_id = None
    if not use_codex_api:
        request_id = _get_setting(room, "codex_local_request_id") or None
    active_thread, active_request = _active_stream_ids(room)
    if not thread_id and active_thread:
        thread_id = active_thread
    if not request_id and active_request:
        request_id = active_request
    if not thread_id and not request_id:
        return
    try:
        client = get_codex_client() if use_codex_api else get_codex_local_client()
        await client.cancel_thread(thread_id, request_id=request_id)
    except Exception:
        pass


def _default_codex_model() -> str:
    raw = (os.getenv("CODEX_DEFAULT_MODEL") or "").strip()
    return raw or "gpt-5-codex"


def _default_codex_approval() -> str:
    raw = (os.getenv("CODEX_APPROVAL_POLICY") or "").strip()
    return raw or "on-request"


def _default_codex_sandbox() -> str:
    raw = (os.getenv("CODEX_SANDBOX_MODE") or "workspace-write").strip()
    return raw or "workspace-write"


def _default_codex_network_access() -> bool:
    raw = os.getenv("CODEX_NETWORK_ACCESS")
    if raw is None:
        return False
    return raw.strip().lower() in {"1", "true", "on", "yes"}


def _pm_repo_workspace_for_dev(dev_room: str) -> Path | None:
    """Return the PM-mounted path to the DEV repo, creating the symlink if needed."""

    from .db import get_agent as _get_agent

    dev = _get_agent(dev_room)
    if dev:
        if hasattr(dev, "_mapping"):
            data = dev._mapping
        elif isinstance(dev, Mapping):
            data = dev
        else:
            data = {
                "room": dev[0] if len(dev) > 0 else None,
                "kind": dev[1] if len(dev) > 1 else None,
                "label": dev[2] if len(dev) > 2 else None,
                "path": dev[3] if len(dev) > 3 else None,
            }
    else:
        data = None
    dev_path = _canonical_repo_path(data["path"] if data else None)
    if not dev_path:
        return None
    pm_ws_raw = _pm_workspace_path() or ensure_pm_workspace("pm", "PM Agent")
    pm_ws = Path(pm_ws_raw).resolve()
    alias = slugify_workspace_name(Path(dev_path).name)
    try:
        mount = link_repo_into_workspace(pm_ws, dev_path, alias=alias)
    except Exception:
        return None
    return mount


def _codex_retry_config() -> tuple[int, float, float]:
    try:
        attempts = max(1, int(os.getenv("CODEX_STREAM_MAX_RETRIES", "3")))
    except Exception:
        attempts = 3
    try:
        base_delay = max(0.1, float(os.getenv("CODEX_STREAM_RETRY_BASE_DELAY", "1")))
    except Exception:
        base_delay = 1.0
    try:
        max_delay = max(
            base_delay, float(os.getenv("CODEX_STREAM_RETRY_MAX_DELAY", "8"))
        )
    except Exception:
        max_delay = max(2.0, base_delay)
    return attempts, base_delay, max_delay


_RETRYABLE_CODEX_ERRORS = (
    "all connection attempts failed",
    "failed to send tool call event",
    "sending into a closed channel",
    "connection refused",
    "connect timed out",
)


def _is_retryable_codex_error(text: str | None) -> bool:
    if not text:
        return False
    low = text.strip().lower()
    return any(token in low for token in _RETRYABLE_CODEX_ERRORS)


def _describe_httpx_error(exc: Exception) -> str:
    if isinstance(exc, httpx.HTTPStatusError):
        detail = None
        try:
            data = exc.response.json()
            if isinstance(data, dict):
                detail = data.get("error") or data.get("detail")
        except Exception:
            detail = None
        if not detail:
            detail = (exc.response.text or "").strip()
        return detail or f"codex adapter HTTP {exc.response.status_code}"
    if isinstance(exc, httpx.RequestError):
        return f"codex adapter request failed: {exc}"
    return f"codex error: {exc}"


def _auto_close_done_enabled() -> bool:
    return os.getenv("AUTO_CLOSE_ON_DONE", "1").strip().lower() in {
        "1",
        "true",
        "on",
        "yes",
    }


DEV_SYSTEM_PROMPT = (
    "You are a focused DEV agent working directly in the repo. Apply commands and "
    "code changes concisely and safely. Report progress via the MCP tool "
    "`dev_task_update` with {task_id, status, summary, details?, evidence?}. "
    "Never wait silently: if blocked, call `dev_task_update` with status "
    "'blocked', a one-line summary, and in details list the specific questions or "
    "options plus your recommended default. Emit heartbeats with "
    "status='in_progress' after meaningful work. When work is reviewable, send "
    "status='ready_for_review' and include `evidence` items of "
    "type='workspace_path' for every file/dir PM should copy. You may also call "
    "`dev_publish_artifacts` to push those paths into the PM workspace. The host "
    "already checks the task_registry MCP server; do not run `/mcp list` or "
    "`codex mcp list` in the shell. If MCP tools are missing, note it once and "
    "fallback to a concise '[task:N] done | status: X | summary' token."
)
DEV_USER_PREFIX = "DEV: "

PM_SYSTEM_PROMPT = (
    "You are the PM orchestrator. Interpret Run Spec blocks, keep tasks moving, "
    "and avoid stalling. ALWAYS register work via the MCP tool `pm_assign_task` so "
    "each task has an owner. Treat `dev_task_update` as the source of truth: when "
    "status='blocked', answer each question in details and optionally re-issue "
    "`pm_assign_task` with clarified instructions. When status='ready_for_review', "
    "copy every `workspace_path` evidence into your workspace via "
    "`pm_copy_from_dev`, run tests, then call `pm_confirm_task` with accepted or "
    "changes_requested. Integration tasks should follow a default loop: copy from "
    "the source DEV room (metadata `source_dev_room` or fallback 'dev') into "
    "review/task:{id} with `pm_copy_from_dev`, perform the checks described in the "
    "task detail/spec snippet, then `pm_confirm_task` with a decision even if "
    "optional tests are unavailable—never stall waiting on installs. Do NOT invent "
    "new tasks or specs unless the Run Spec explicitly asks. You may use "
    "`task_get_state` or `pm_list_tasks_for_dev` to triage workloads. The backend "
    "pre-verifies the task_registry MCP server, so do not run `/mcp list` or "
    "related shell commands; just proceed. If MCP tools vanish, log once, ask the "
    "user to start `tools/task_registry_mcp_server.py`, then fall back to textual "
    "status tokens. Keep instructions concise."
)
PM_USER_PREFIX = "PM: "


def _agent_kind(room: str) -> str:
    try:
        from .db import get_agent as _get_agent

        ag = _get_agent(room)
        if ag:
            return ag["kind"]
    except Exception:
        pass
    return "pm" if room.startswith("pm") else "dev"


def _prompts_for_room(room: str) -> tuple[str, str]:
    kind = _agent_kind(room)
    defaults = (
        (PM_SYSTEM_PROMPT, PM_USER_PREFIX)
        if kind == "pm"
        else (DEV_SYSTEM_PROMPT, DEV_USER_PREFIX)
    )
    try:
        settings = get_settings(room)
    except Exception:
        settings = {}
    sys_p = settings.get("system_prompt") or defaults[0]
    user_pref = settings.get("user_prompt_prefix") or defaults[1]
    return sys_p, user_pref


def _apply_prompts(system_prompt: str, user_prefix: str, message: str) -> str:
    parts = []
    if system_prompt:
        parts.append(system_prompt.strip())
    if user_prefix:
        parts.append(f"{user_prefix}{message}")
    else:
        parts.append(message)
    return "\n\n".join(parts)


CODEX_ALLOWED_MODELS = [
    "gpt-5-codex",
    "gpt-5-codex low",
    "gpt-5-codex medium",
    "gpt-5-codex high",
    "gpt-5 minimal",
    "gpt-5 low",
    "gpt-5 medium",
    "gpt-5 high",
]

CODEX_APPROVAL_CHOICES = ["untrusted", "on-request", "on-failure", "never"]
CODEX_SANDBOX_CHOICES = [
    "workspace-write",
    "read-only",
    "danger-full-access",
]
BOOL_CHOICES = ["on", "off"]
DANGER_CHOICES = ["on", "off", "confirm"]

_APPROVAL_USAGE = "|".join(CODEX_APPROVAL_CHOICES)
_SANDBOX_USAGE = "|".join(CODEX_SANDBOX_CHOICES)

_CODEX_ALLOWED_LOOKUP = {m.lower(): m for m in CODEX_ALLOWED_MODELS}
_MCP_PREFLIGHT_OK = False
_MCP_PREFLIGHT_ERR: str | None = None


def _default_full_auto(provider: str | None) -> bool:
    return (provider or "").strip().lower() == "codex-local"


def _task_registry_mcp_preflight() -> bool:
    """
    Ensure the task_registry MCP server is runnable before kicking off Codex turns.

    Returns True if a single health probe succeeded for this app lifetime; False if it
    failed. Cached success to avoid repeated subprocess launches.
    """

    global _MCP_PREFLIGHT_OK, _MCP_PREFLIGHT_ERR
    if _MCP_PREFLIGHT_OK:
        return True

    # Fast in-process health check via TaskRegistry (no subprocess/network)
    try:
        from .task_registry import TaskRegistry

        reg = TaskRegistry()
        res = reg.health()
        if res.get("status") == "ok":
            _MCP_PREFLIGHT_OK = True
            _MCP_PREFLIGHT_ERR = None
            return True
    except Exception as exc:
        _MCP_PREFLIGHT_ERR = f"in-process health failed: {exc}"

    python_bin = Path(sys.executable).resolve()
    env = os.environ.copy()
    env.setdefault(
        "TASK_REGISTRY_API_BASE",
        os.getenv("TASK_REGISTRY_API_BASE", "http://localhost:8800"),
    )
    repo_root: Path | None = None
    env_repo = os.getenv("REPO_ROOT")
    if env_repo:
        try:
            cand = Path(env_repo).resolve()
            if (cand / "tools/task_registry_mcp_server.py").exists():
                repo_root = cand
        except Exception:
            repo_root = None
    if repo_root is None:
        cand = Path(__file__).resolve().parent.parent
        if (cand / "tools/task_registry_mcp_server.py").exists():
            repo_root = cand
    if repo_root is None:
        cand = Path.cwd()
        if (cand / "tools/task_registry_mcp_server.py").exists():
            repo_root = cand
    repo_root = repo_root or Path(__file__).resolve().parent.parent
    mcp_script = repo_root / "tools" / "task_registry_mcp_server.py"
    cmd = [str(python_bin), str(mcp_script), "--health"]
    existing_py = env.get("PYTHONPATH")
    env["PYTHONPATH"] = (
        f"{repo_root}{os.pathsep}{existing_py}" if existing_py else str(repo_root)
    )
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(repo_root),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=20,
        )
        if proc.returncode == 0:
            _MCP_PREFLIGHT_OK = True
            _MCP_PREFLIGHT_ERR = None
            return True
        _MCP_PREFLIGHT_ERR = (proc.stdout or "").strip() or (proc.stderr or "").strip()
        return False
    except Exception as exc:
        _MCP_PREFLIGHT_ERR = str(exc)
        return False


def _default_plan_tool_enabled() -> bool:
    raw = (os.getenv("CODEX_INCLUDE_PLAN_TOOL") or "1").strip().lower()
    return raw in {"1", "true", "on", "yes"}


def _default_provider() -> str:
    raw = (os.getenv("PROVIDER") or "codex-local").strip().lower()
    if not raw:
        raw = "codex-local"
    if raw == "codex":
        return "codex-api"
    return raw


def _normalize_provider(value: str | None) -> str:
    if value is None:
        return _default_provider()
    normalized = value.strip().lower()
    if not normalized:
        return _default_provider()
    if normalized == "codex":
        return "codex-api"
    return normalized


async def _codex_mcp_list_summary() -> str:
    def _health_line() -> str:
        try:
            from .task_registry import TaskRegistry

            reg = TaskRegistry()
            try:
                res = reg.health()
            finally:
                reg.close()
            status = res.get("status", "unknown")
            detail = res.get("detail") or res.get("message")
            extra = f" ({detail})" if detail else ""
            return f"- task_registry_health: {status}{extra}"
        except Exception as exc:  # pragma: no cover - defensive
            return f"- task_registry_health: error {exc}"

    try:
        entries = await codex_mcp_list_entries()
    except CodexCLIError as exc:
        text = str(exc)
        # Fallback: if codex CLI is missing, probe task_registry health directly
        if "codex binary not found" in text.lower():
            lines = [_health_line()]
            try:
                tools = await task_registry_tools_list()
                if tools:
                    lines.append("task_registry tools:")
                    lines.extend(f"- {name}" for name in tools)
            except Exception:  # pragma: no cover - diagnostic fallback
                pass
            return "MCP servers:\n" + "\n".join(lines)
        return text
    if not entries:
        # Fallback to task_registry direct probe to aid diagnostics.
        lines = [_health_line()]
        try:
            tools = await task_registry_tools_list()
            if tools:
                lines.append("task_registry tools:")
                lines.extend(f"- {name}" for name in tools)
        except Exception:  # pragma: no cover - diagnostic fallback
            pass
        return "MCP servers:\n" + "\n".join(lines)
    data = entries
    lines: list[str] = []
    for entry in data:
        if not isinstance(entry, dict):
            continue
        name = entry.get("name") or entry.get("id") or "<unnamed>"
        enabled = entry.get("enabled", True)
        status = "enabled" if enabled else "disabled"
        summary = (
            entry.get("summary")
            or entry.get("command")
            or entry.get("url")
            or entry.get("cwd")
            or ""
        )
        if summary:
            lines.append(f"- {name}: {status} — {summary}")
        else:
            lines.append(f"- {name}: {status}")
    has_task_registry = any(
        isinstance(entry, dict)
        and (entry.get("name") or entry.get("id")) == "task_registry"
        and entry.get("enabled", True)
        for entry in data
    )
    tools_lines: list[str] = []
    if has_task_registry:
        lines.append(_health_line())
        try:
            tools = await task_registry_tools_list()
            if tools:
                tools_lines.append("task_registry tools:")
                tools_lines.extend(f"- {name}" for name in tools)
            else:
                tools_lines.append("task_registry tools: none reported")
        except Exception as exc:  # pragma: no cover - diagnostic path
            tools_lines.append(f"task_registry tools: error {exc}")
    if not lines:
        return "No MCP servers configured."
    header = "MCP servers:\n"
    summary = header + "\n".join(lines)
    if tools_lines:
        summary += "\n" + "\n".join(tools_lines)
    return summary


SLASH_COMMANDS: list[dict[str, Any]] = [
    {
        "command": "/status",
        "usage": "/status",
        "description": "Show provider, model, sandbox, approval, and network settings.",
    },
    {
        "command": "/model",
        "usage": "/model <name>",
        "description": "Pin a Codex model (e.g., gpt-5-codex, gpt-4.1-mini).",
        "options": CODEX_ALLOWED_MODELS,
    },
    {
        "command": "/approvals",
        "usage": f"/approvals <{_APPROVAL_USAGE}>",
        "description": "Set the Codex approval policy for this room.",
        "options": CODEX_APPROVAL_CHOICES,
    },
    {
        "command": "/sandbox",
        "usage": f"/sandbox <{_SANDBOX_USAGE}>",
        "description": "Control Codex sandbox mode for the room's workspace.",
        "options": CODEX_SANDBOX_CHOICES,
    },
    {
        "command": "/network",
        "usage": "/network <on|off>",
        "description": "Enable or disable outbound network access for Codex runs.",
        "options": BOOL_CHOICES,
    },
    {
        "command": "/open",
        "usage": "/open <path>",
        "description": "Stream a file through the Codex adapter.",
    },
    {
        "command": "/apply",
        "usage": "/apply <patch>",
        "description": "Send a patch for review or application depending on mode.",
    },
    {
        "command": "/to-dev",
        "usage": "/to-dev <message>",
        "description": "Forward the PM note directly to the DEV room.",
    },
    {
        "command": "/task",
        "usage": "/task <title and detail>",
        "description": "Create and dispatch a one-off task to DEV.",
    },
    {
        "command": "/init",
        "usage": "/init [pm|dev|path] [force]",
        "description": (
            "Create an AGENTS.md with Codex instructions in the current "
            "workspace or a target path."
        ),
    },
    {
        "command": "/profile",
        "usage": "/profile <name>",
        "description": "Set a Codex config profile for this room.",
    },
    {
        "command": "/plan",
        "usage": "/plan <on|off>",
        "description": "Toggle including the plan tool in Codex.",
        "options": BOOL_CHOICES,
    },
    {
        "command": "/full-auto",
        "usage": "/full-auto <on|off>",
        "description": "Enable/disable Codex CLI --full-auto convenience mode.",
        "options": BOOL_CHOICES,
    },
    {
        "command": "/danger",
        "usage": "/danger <on|off|confirm>",
        "description": (
            "Dangerous: bypass approvals & sandbox (requires /danger confirm)."
        ),
        "options": DANGER_CHOICES,
    },
    {
        "command": "/config",
        "usage": "/config <k=v ...> | /config --clear",
        "description": "Set additional -c overrides passed to Codex CLI.",
    },
    {
        "command": "/mcp",
        "usage": "/mcp list",
        "description": (
            "Run `codex mcp list` so you can confirm task registry tools are "
            "registered."
        ),
    },
]


def _resolve_agent_path(raw: str | None) -> str | None:
    if not raw:
        return None
    try:
        p = Path(raw)
        if p.is_absolute():
            return str(p)
        return str(safe_path(raw))
    except Exception:
        return raw


def _pm_workspace_for_room(room: str) -> Path | None:
    from .db import get_agent as _get_agent

    agent = _get_agent(room)
    if not agent:
        return None
    if hasattr(agent, "_mapping"):
        data = agent._mapping
    elif isinstance(agent, Mapping):
        data = agent
    else:
        data = {
            "room": agent[0] if len(agent) > 0 else None,
            "kind": agent[1] if len(agent) > 1 else None,
            "label": agent[2] if len(agent) > 2 else None,
            "path": agent[3] if len(agent) > 3 else None,
        }
    kind = data.get("kind") or ("pm" if room.startswith("pm") else "dev")
    if kind != "pm":
        return None
    workspace = data.get("path")
    if not workspace:
        workspace = ensure_pm_workspace(room, data.get("label"))
        update_agent_path(room, workspace)
    try:
        return Path(workspace).expanduser().resolve()
    except Exception:
        return Path(workspace)


def _ensure_pm_repo_link(
    room: str, repo_root: Path, alias_hint: str | None = None
) -> tuple[Path | None, str | None]:
    workspace = _pm_workspace_for_room(room)
    if not workspace:
        return None, None
    try:
        mount = link_repo_into_workspace(workspace, repo_root, alias_hint)
        return mount, None
    except Exception as exc:
        logger.warning(
            "failed to link repo %s into workspace %s: %s", repo_root, workspace, exc
        )
        return None, str(exc)


async def health(request: Request) -> JSONResponse:
    return JSONResponse({"status": "ok", "ts": datetime.now(UTC).isoformat()})


def _merge_message_with_context(
    message: str, context_payload: Any
) -> tuple[str, dict[str, Any] | None]:
    if not context_payload:
        return message, None
    files: Any
    images: Any = None
    if isinstance(context_payload, dict):
        files = context_payload.get("files")
        images = context_payload.get("images")
    else:
        files = context_payload
    if not isinstance(files, list):
        files = []
    merged: list[tuple[str, str]] = []
    meta_files: list[dict[str, Any]] = []
    for entry in files:
        if not isinstance(entry, dict):
            continue
        raw_path = (entry.get("path") or "").strip()
        content = entry.get("content")
        if not raw_path or not isinstance(content, str):
            continue
        display = (entry.get("display") or raw_path).strip() or raw_path
        truncated = bool(entry.get("truncated"))
        size_raw = entry.get("bytes") or len(content.encode("utf-8"))
        try:
            size_int = int(size_raw)
        except Exception:
            size_int = len(content.encode("utf-8"))
        merged.append((raw_path, content))
        meta_files.append(
            {
                "path": raw_path,
                "display": display,
                "bytes": size_int,
                "truncated": truncated,
            }
        )
    meta_images: list[dict[str, Any]] = []
    if isinstance(images, list):
        for entry in images:
            if not isinstance(entry, dict):
                continue
            raw_path = (entry.get("path") or "").strip()
            if not raw_path:
                continue
            display = (entry.get("display") or raw_path).strip() or raw_path
            meta_images.append({"path": raw_path, "display": display})

    if not merged and not meta_images:
        return message, None
    ctx_lines = [f">>> {path}\n{body}".rstrip() for path, body in merged]
    base = message.strip()
    combined = (
        (f"{base}\n\n" + "\n\n".join(ctx_lines) if base else "\n\n".join(ctx_lines))
        if merged
        else message
    )
    meta: dict[str, Any] = {"original": message}
    if meta_files:
        meta["files"] = meta_files
    if meta_images:
        meta["images"] = meta_images
    return combined, meta


def _prepare_timeline(rows: Iterable[Any]) -> list[dict[str, Any]]:
    prepared: list[dict[str, Any]] = []
    last_agent_idx: int | None = None
    for row in rows:
        if hasattr(row, "_mapping"):
            item = dict(row._mapping)
        elif isinstance(row, dict):
            item = dict(row)
        else:
            # Fallback for tuple rows: (ts, kind, role, type, text, context)
            item = {
                "ts": row[0] if len(row) > 0 else None,
                "kind": row[1] if len(row) > 1 else None,
                "role": row[2] if len(row) > 2 else None,
                "type": row[3] if len(row) > 3 else None,
                "text": row[4] if len(row) > 4 else None,
                "context": row[5] if len(row) > 5 else None,
            }
        ctx = item.get("context")
        if isinstance(ctx, str) and ctx:
            try:
                item["context"] = json.loads(ctx)
            except Exception:
                item["context"] = None
        elif isinstance(ctx, dict):
            item["context"] = ctx
        else:
            item["context"] = None
        if item.get("kind") == "evt":
            item["text"] = _format_timeline_event_text(
                item.get("type"), item.get("text")
            )
            if (item.get("type") or "").lower() == "done":
                # Mark the most recent agent message as done and hide this event in UI
                if last_agent_idx is not None and last_agent_idx < len(prepared):
                    prepared[last_agent_idx]["done"] = True
                item["render"] = False
        if item.get("kind") == "msg":
            if item.get("role") not in {"you", "user"}:
                last_agent_idx = len(prepared)
        prepared.append(item)
    return prepared


async def chat_send(request: Request) -> JSONResponse:
    room = request.path_params.get("room", "default")
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse({"error": "invalid json"}, status_code=400)

    message = (payload or {}).get("message")
    role = (payload or {}).get("role", "user")
    if not message:
        return JSONResponse({"error": "message required"}, status_code=422)

    context_payload = (payload or {}).get("context") or (payload or {}).get(
        "context_payload"
    )
    merged, context_meta = _merge_message_with_context(message, context_payload)
    if not merged:
        return JSONResponse({"error": "message required"}, status_code=422)
    await _enqueue_message(room, merged, role, context=context_meta)
    # Return immediately; events will stream to listeners
    return JSONResponse({"queued": True, "room": room})


async def run_spec_preview(request: Request) -> JSONResponse:
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse({"error": "invalid json"}, status_code=400)
    md = str((payload or {}).get("markdown", ""))
    if not md.strip():
        return JSONResponse({"error": "markdown required"}, status_code=422)
    try:
        from .run_spec_parser import RunSpecError, parse_run_spec, serialize_blocks

        blocks = parse_run_spec(md)
        return JSONResponse({"blocks": serialize_blocks(blocks)})
    except RunSpecError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except Exception as exc:  # pragma: no cover - defensive
        return JSONResponse({"error": str(exc)}, status_code=500)


async def sse_events(request: Request) -> StreamingResponse:
    room = request.path_params.get("room", "default")
    once = request.query_params.get("once") == "1"

    async def event_gen() -> AsyncIterator[bytes]:
        # Initial hello event
        yield _sse_data({"type": "hello", "room": room}).encode()
        # Then stream room events
        try:
            async for evt in broadcast.stream(room):
                yield _sse_data(evt).encode()
                if once:
                    return
        except asyncio.CancelledError:
            return

    return StreamingResponse(
        event_gen(), media_type="text/event-stream", headers=SSE_HEADERS
    )


async def api_task_registry_assign(request: Request) -> JSONResponse:
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse({"error": "invalid json"}, status_code=400)
    if not isinstance(payload, dict):
        return JSONResponse({"error": "invalid json"}, status_code=400)
    task_id = _strip_or_none(payload.get("task_id"))
    dev_room = _strip_or_none(payload.get("dev_agent_id"))
    instructions = str(payload.get("instructions") or "").strip()
    summary = str(payload.get("summary") or "").strip()
    if not task_id:
        return JSONResponse({"error": "task_id required"}, status_code=422)
    if not dev_room:
        return JSONResponse({"error": "dev_agent_id required"}, status_code=422)
    if not instructions:
        return JSONResponse({"error": "instructions required"}, status_code=422)
    if not _instructions_are_concrete(instructions):
        return JSONResponse(
            {
                "error": (
                    f"instructions too short or vague "
                    f"(min {MIN_INSTRUCTION_CHARS} chars with structure). "
                    f"{_instructions_template_hint()}"
                )
            },
            status_code=422,
        )
    if not summary:
        first_line = instructions.splitlines()[0] if instructions else ""
        summary = first_line[:160] if first_line else instructions[:160]
    metadata = payload.get("metadata")
    if metadata is not None and not isinstance(metadata, dict):
        return JSONResponse({"error": "metadata must be an object"}, status_code=422)
    if metadata is None:
        metadata = {}
    workspace_path = _strip_or_none(metadata.get("workspace_path"))
    if not workspace_path:
        return JSONResponse(
            {
                "error": (
                    "metadata.workspace_path required for evidence copy/review "
                    "(e.g., review/task:3)."
                )
            },
            status_code=422,
        )
    try:
        from .db import get_agent as _get_agent

        agent_row = _get_agent(dev_room)
    except Exception:
        agent_row = None
    if not agent_row:
        return JSONResponse(
            {"error": f"Unknown dev agent '{dev_room}'"}, status_code=404
        )
    if hasattr(agent_row, "_mapping"):
        assignee_label = agent_row._mapping.get("label")
    elif isinstance(agent_row, Mapping):
        assignee_label = agent_row.get("label")
    else:
        assignee_label = agent_row[2] if agent_row else None
    registry = get_task_registry()
    try:
        record = registry.assign_task(
            task_id=task_id,
            dev_room=dev_room,
            summary=summary,
            instructions=instructions,
            pm_room=_strip_or_none(payload.get("pm_room")) or "pm",
            assignee_label=assignee_label,
            title=_strip_or_none(payload.get("title")),
            detail=_strip_or_none(payload.get("detail")),
            spec_snippet=_strip_or_none(payload.get("spec_snippet")),
            source_doc=_strip_or_none(payload.get("source_doc")),
            ordinal=_int_or_none(payload.get("ordinal")),
            metadata=metadata,
        )
    except TaskRegistryError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    history = registry.list_updates(task_id, limit=5)
    task_payload = _serialize_task_payload(record, history=history)
    await _publish_task_registry_event("assigned", task_payload)
    # Immediately nudge the DEV agent so no manual kick is required.
    try:
        asyncio.create_task(
            _nudge_dev_after_assign(
                task_id,
                dev_room,
                instructions,
                assigned_ts=record.updated_ts,
            )
        )
    except Exception:  # pragma: no cover - best-effort
        pass
    return JSONResponse({"task": task_payload})


async def api_task_registry_dev_update(request: Request) -> JSONResponse:
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse({"error": "invalid json"}, status_code=400)
    if not isinstance(payload, dict):
        return JSONResponse({"error": "invalid json"}, status_code=400)
    task_id = _strip_or_none(payload.get("task_id"))
    status = _strip_or_none(payload.get("status"))
    summary = _strip_or_none(payload.get("summary"))
    if not task_id:
        return JSONResponse({"error": "task_id required"}, status_code=422)
    if not status:
        return JSONResponse({"error": "status required"}, status_code=422)
    if not summary:
        return JSONResponse({"error": "summary required"}, status_code=422)
    details_raw = payload.get("details")
    details = None
    if details_raw is not None:
        details = str(details_raw).strip() or None
    evidence = payload.get("evidence")
    if evidence is not None and not isinstance(evidence, list):
        return JSONResponse({"error": "evidence must be a list"}, status_code=422)
    actor_room = _strip_or_none(payload.get("actor_room"))
    if not actor_room:
        actor_room = _strip_or_none(request.headers.get("X-Agent-Room"))
    actor_kind = _strip_or_none(payload.get("actor_kind")) or "dev"
    registry = get_task_registry()

    async def _active_task_hints(assignee: str) -> str:
        try:
            active = registry.list_tasks(
                states=[TaskState.IN_PROGRESS], assignee_room=assignee, limit=3
            )
        except Exception:
            active = []
        if not active:
            return "No other in-progress tasks found for your room."
        names = ", ".join(rec.task_id for rec in active)
        return f"Current in-progress task_ids for '{assignee}': {names}"

    try:
        record = registry._record_for(task_id)  # type: ignore[attr-defined]
    except Exception:
        hint = await _active_task_hints(actor_room or "dev")
        await _notify_room(
            actor_room or "dev",
            f"Task '{task_id}' is unknown. {hint}",
        )
        return JSONResponse(
            {"error": f"unknown task '{task_id}'; {hint}"}, status_code=404
        )

    expected_room = record.assignee_room or "dev"
    if actor_room and actor_room != expected_room:
        msg = (
            f"task {task_id} is assigned to '{expected_room}'; "
            f"you sent '{actor_room}'. Use task_id '{task_id}' from room "
            f"'{expected_room}'."
        )
        await _notify_room(actor_room, msg)
        return JSONResponse({"error": msg}, status_code=409)
    actor_room = expected_room
    if record.state == TaskState.DONE:
        auto_reopen = os.getenv("AUTO_REOPEN_ON_DONE", "1").strip().lower() in {
            "1",
            "true",
            "on",
            "yes",
        }
        if auto_reopen and status.lower() != TaskState.DONE:
            try:
                reopened = registry.record_update(
                    task_id=task_id,
                    status=TaskState.IN_PROGRESS,
                    summary="Reopened after PM change request",
                    details=None,
                    actor_room="pm",
                    actor_kind="pm",
                    evidence=None,
                )
                history = registry.list_updates(task_id, limit=5)
                await _publish_task_registry_event(
                    "reopened", _serialize_task_payload(reopened, history=history)
                )
                record = reopened
            except Exception:
                pass
        if record.state == TaskState.DONE:
            hint = await _active_task_hints(expected_room)
            msg = f"task {task_id} is already done; no further updates accepted. {hint}"
            await _notify_room(expected_room, msg)
            return JSONResponse({"error": msg}, status_code=409)
    try:
        record = registry.record_update(
            task_id=task_id,
            status=status,
            summary=summary,
            details=details,
            actor_room=actor_room or "dev",
            actor_kind=actor_kind,
            evidence=evidence,
        )
    except TaskRegistryError as exc:
        err_text = str(exc)
        lower = err_text.lower()
        dev_room = actor_room or "dev"
        if "already done" in lower:
            hint = await _active_task_hints(dev_room)
            active_for_dev = ", ".join(_active_task_ids_for_dev(dev_room)) or "none"
            await _notify_room(
                dev_room,
                (
                    f"task {task_id} is already done; no further updates accepted. "
                    f"{hint}"
                ),
            )
            # Also alert PM so a new assignment can be issued.
            await _notify_room(
                "pm",
                (
                    f"DEV tried to update {task_id} but it is done. "
                    f"In-progress tasks for '{dev_room}': {active_for_dev}. "
                    "Use pm_assign_task to re-route work."
                ),
            )
            try:
                await _publish_event(dev_room, {"type": "done", "text": err_text})
            except Exception:
                pass
            return JSONResponse({"error": err_text, "stop": True}, status_code=409)
        if "unknown task" in lower or "unknown" in lower:
            open_ids = _active_task_ids_for_dev(dev_room)
            current_for_dev = ", ".join(open_ids) or "none"
            await _notify_room(
                dev_room,
                (
                    f"task {task_id} is unknown. "
                    f"Current in-progress tasks for you: {current_for_dev}. "
                    "Switch to the latest assignment."
                ),
            )
            await _notify_room(
                "pm",
                (
                    f"DEV reported unknown task {task_id}. "
                    f"In-progress for '{dev_room}': {current_for_dev}."
                ),
            )
            try:
                await _publish_event(dev_room, {"type": "done", "text": err_text})
            except Exception:
                pass
            return JSONResponse({"error": err_text, "stop": True}, status_code=404)
        return JSONResponse({"error": err_text}, status_code=400)
    if status.lower() == TaskState.BLOCKED:
        lower_summary = summary.lower()
        if any(pat in lower_summary for pat in _INSTRUCTION_GAP_PATTERNS):
            try:
                await _flag_missing_requirements(
                    task_id, summary=summary, details=details, record=record
                )
            except Exception:
                pass
    history = registry.list_updates(task_id, limit=5)
    task_payload = _serialize_task_payload(record, history=history)
    await _publish_task_registry_event("updated", task_payload)
    if status == TaskState.READY_FOR_REVIEW:
        try:
            asyncio.create_task(_auto_pm_review(task_payload))
            asyncio.create_task(_auto_verify_task(task_payload))
        except Exception:
            pass
    return JSONResponse({"task": task_payload})


async def api_task_registry_confirm(request: Request) -> JSONResponse:
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse({"error": "invalid json"}, status_code=400)
    if not isinstance(payload, dict):
        return JSONResponse({"error": "invalid json"}, status_code=400)
    task_id = _strip_or_none(payload.get("task_id"))
    decision = _strip_or_none(payload.get("decision"))
    if not task_id:
        return JSONResponse({"error": "task_id required"}, status_code=422)
    if not decision:
        return JSONResponse({"error": "decision required"}, status_code=422)
    # If PM is confirming its own task, skip auto-review flow; confirmation is final.
    # (Auto-review is only for DEV->PM handoff.)
    notes_raw = payload.get("notes")
    notes = None
    if notes_raw is not None:
        notes = str(notes_raw).strip() or None
    registry = get_task_registry()
    try:
        # If task is BLOCKED due to iteration cap, require explicit reopen.
        try:
            current = registry._record_for(task_id)  # type: ignore[attr-defined]
            if current.state == TaskState.BLOCKED:
                return JSONResponse(
                    {
                        "error": (
                            "Task is BLOCKED (iteration cap or manual block). "
                            "Reopen to in_progress before confirming."
                        )
                    },
                    status_code=409,
                )
        except Exception:
            pass
        record = registry.confirm_task(
            task_id=task_id,
            decision=decision,
            notes=notes,
            actor_room=_strip_or_none(payload.get("actor_room")) or "pm",
            actor_kind=_strip_or_none(payload.get("actor_kind")) or "pm",
        )
    except TaskRegistryError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    history = registry.list_updates(task_id, limit=5)
    task_payload = _serialize_task_payload(record, history=history)
    await _publish_task_registry_event("confirmed", task_payload)
    try:
        # Sync UI tasks table if this is a numeric task:X id.
        if task_id.startswith("task:"):
            raw_num = task_id.split("task:", 1)[1]
            if raw_num.isdigit():
                from .db import set_task_status

                set_task_status(
                    int(raw_num),
                    "done" if decision == "accepted" else "in_progress",
                )
    except Exception:
        pass

    # Auto-create a follow-up DEV task when PM marks integration changes_requested.
    if decision == "changes_requested":
        try:
            asyncio.create_task(
                _spawn_followup_dev_task(task_id, record, notes or record.detail)
            )
        except Exception:
            pass
    else:
        # When a follow-up is accepted, re-run parent task checks if metadata links it.
        try:
            meta = record.metadata or {}
            parent = meta.get("parent_task")
            if parent:
                asyncio.create_task(_auto_verify_task({"task_id": parent}))
        except Exception:
            pass
    return JSONResponse({"task": task_payload})


async def api_task_registry_stream(request: Request) -> StreamingResponse:
    """
    Server-sent events stream for task registry updates.

    Emits lines in SSE format:
      event: task
      data: {"event":"updated","task":{...}}

    Includes periodic comments as keep-alives.
    """

    async def event_source():
        # Keep-alive every 25s to stop idle timeouts.
        keepalive = 25.0
        last_beat = time.perf_counter()
        try:
            async for evt in broadcast.stream(TASK_STREAM_ROOM):
                now = time.perf_counter()
                if now - last_beat >= keepalive:
                    yield b": keep-alive\n\n"
                    last_beat = now
                payload = json.dumps(evt, separators=(",", ":")).encode("utf-8")
                yield b"event: task\ndata: " + payload + b"\n\n"
        except asyncio.CancelledError:
            # Client disconnected; just exit.
            return

    return StreamingResponse(event_source(), media_type="text/event-stream")


async def api_task_registry_list(request: Request) -> JSONResponse:
    states_raw = request.query_params.get("states")
    states = None
    if states_raw:
        states = [s.strip() for s in states_raw.split(",") if s.strip()]
    include_history = False
    per_history = request.query_params.get("history")
    history_limit = 0
    if per_history:
        try:
            history_limit = max(0, int(per_history))
            include_history = history_limit > 0
        except ValueError:
            history_limit = 0
            include_history = False
    limit = _int_or_none(request.query_params.get("limit"))
    registry = get_task_registry()
    records = registry.list_tasks(
        states=states,
        assignee_room=_strip_or_none(request.query_params.get("assignee")),
        limit=limit,
    )
    history_map: dict[str, Any] = {}
    if include_history and records:
        history_map = registry.list_updates_for_tasks(
            [r.task_id for r in records], per_task_limit=history_limit or 3
        )
    tasks_payload = [
        _serialize_task_payload(rec, history=history_map.get(rec.task_id))
        for rec in records
    ]
    return JSONResponse({"tasks": tasks_payload})


# One-time UI/registry reconcile hook (used at startup)
def reconcile_ui_tasks_with_registry() -> list[int]:
    """
    Align UI tasks (db.tasks) to registry states for matching task:<id> entries.
    Returns a list of task ids that were updated.
    """

    changed: list[int] = []
    try:
        reg = get_task_registry()
        reg_tasks = {t.task_id: t for t in reg.list_tasks()}
        for row in list_tasks("pm"):
            tid = row["id"]
            task_id = f"task:{tid}"
            reg_task = reg_tasks.get(task_id)
            if not reg_task:
                continue
            if reg_task.state == TaskState.DONE and row["status"] != "done":
                set_task_status(tid, "done")
                changed.append(tid)
            elif reg_task.state == TaskState.FAILED and row["status"] != "failed":
                set_task_status(tid, "failed")
                changed.append(tid)
    except Exception:
        return changed
    return changed


def reconcile_active_task_flags() -> list[int]:
    """
    Keep pm_active/pm_active_task aligned with the registry.

    - For any UI task marked in_progress (or hinted by pm_active_task), mirror
      registry DONE/FAILED states into db.tasks.
    - If an in_progress task's registry state moves to READY_FOR_REVIEW while
      PM is idle, requeue it as retry so the PM loop can re-dispatch and avoid
      getting stuck after a changes_requested cycle.
    - If no in-progress tasks remain, clear pm_active and pm_active_task so the
      PM loop can idle/dispatch correctly.
    """

    changed: list[int] = []
    try:
        from .db import (
            get_setting,
            list_tasks,
            set_setting,
            set_task_status,
        )

        reg = get_task_registry()
        active_hint_raw = get_setting("pm", "pm_active_task") or ""
        active_hint = None
        try:
            active_hint = int(active_hint_raw) if active_hint_raw else None
        except Exception:
            active_hint = None

        tasks = list_tasks("pm")
        tasks_by_id = {t["id"]: t for t in tasks}

        in_progress = [t for t in tasks if t["status"] == "in_progress"]
        target_ids = {t["id"] for t in in_progress}
        if active_hint:
            target_ids.add(active_hint)

        for tid in target_ids:
            task_id = f"task:{tid}"
            try:
                rec = reg._record_for(task_id)  # type: ignore[attr-defined]
            except Exception:
                continue
            if rec.state == TaskState.DONE:
                set_task_status(tid, "done")
                changed.append(tid)
            elif rec.state == TaskState.FAILED:
                set_task_status(tid, "failed")
                changed.append(tid)
            elif rec.state == TaskState.READY_FOR_REVIEW:
                row = tasks_by_id.get(tid)
                actor = getattr(rec, "last_update_actor", None)
                if row and row["status"] == "in_progress" and actor != "pm":
                    # Requeue so dispatch_ready_tasks will pick it up again.
                    set_task_status(tid, "retry")
                    changed.append(tid)

        remaining = [t for t in list_tasks("pm") if t["status"] == "in_progress"]
        if not remaining:
            set_setting("pm", "pm_active", "0")
            set_setting("pm", "pm_active_task", "")
        else:
            # If the active hint no longer matches an in-progress task, clear it.
            hint = get_setting("pm", "pm_active_task") or ""
            if hint and all(str(t["id"]) != hint for t in remaining):
                set_setting("pm", "pm_active_task", "")
    except Exception:
        return changed
    return changed


async def _maybe_nag_stale_dev_tasks() -> list[str]:
    """
    Nudge DEV when an in-progress task has no DEV heartbeat for too long.

    Triggers when last update came from PM (or non-DEV) and age exceeds
    STALE_DEV_HEARTBEAT_MIN. Marks the task BLOCKED and sends a reminder to the
    assignee room.
    """

    global _LAST_STALE_HEARTBEAT_CHECK
    now_sec = time.time()
    if now_sec - _LAST_STALE_HEARTBEAT_CHECK < STALE_DEV_HEARTBEAT_CHECK_SEC:
        return []
    _LAST_STALE_HEARTBEAT_CHECK = now_sec

    try:
        reg = get_task_registry()
    except Exception:
        return []

    stale: list[str] = []
    now_dt = datetime.now(UTC)
    for rec in reg.list_tasks(states=[TaskState.IN_PROGRESS]):
        assignee = (rec.assignee_room or "").strip().lower()
        if assignee == "pm":
            continue
        actor = (getattr(rec, "last_update_actor", "") or "").strip().lower()
        if actor == "dev":
            continue
        ts = getattr(rec, "last_update_ts", None) or rec.updated_ts
        dt = _parse_iso_ts(ts)
        if not dt:
            continue
        age_min = (now_dt - dt).total_seconds() / 60
        if age_min < STALE_DEV_HEARTBEAT_MIN:
            continue
        summary = (
            "Awaiting DEV heartbeat; last update was "
            f"{age_min:.1f} minutes ago from PM."
        )
        try:
            reg.record_update(
                task_id=rec.task_id,
                status=TaskState.BLOCKED,
                summary=summary,
                details=None,
                actor_room="pm",
                actor_kind="pm",
            )
        except Exception:
            pass
        try:
            if rec.task_id.startswith("task:"):
                raw = rec.task_id.split("task:", 1)[1]
                if raw.isdigit():
                    set_task_status(int(raw), "blocked")
        except Exception:
            pass
        msg = (
            f"[{rec.task_id}] Waiting for dev_task_update: last PM update was "
            f"{age_min:.1f} minutes ago. Please send status or "
            "ready_for_review with evidence."
        )
        try:
            target_room = assignee or "dev"
            await _enqueue_message(target_room, msg, role="pm-agent")
        except Exception:
            pass
        stale.append(rec.task_id)
    return stale


def _pm_test_limit() -> int:
    try:
        return max(1, int(os.getenv("PM_TEST_ITR_LIMIT", "3")))
    except Exception:
        return 3


async def _spawn_followup_dev_task(
    parent_task_id: str,
    record,
    reason: str | None,
) -> None:
    """
    When PM integration confirms with changes_requested, spawn a DEV follow-up task
    up to PM_TEST_ITR_LIMIT times. The new task is assigned immediately via the
    registry and mirrored into the UI task list.
    """

    limit = _pm_test_limit()
    meta = record.metadata or {}
    current_itr = int(meta.get("pm_test_itr", 0) or 0)
    if current_itr >= limit:
        # Block the parent integration task and surface a clear PM notice.
        try:
            reg = get_task_registry()
            blocked = reg.record_update(
                task_id=parent_task_id,
                status=TaskState.BLOCKED,
                summary=(
                    f"Iteration cap reached (PM_TEST_ITR_LIMIT={limit}); "
                    "awaiting manual intervention."
                ),
                details=reason,
                actor_room="pm",
                actor_kind="pm",
                evidence=None,
            )
            history = reg.list_updates(parent_task_id, limit=5)
            await _publish_task_registry_event(
                "updated", _serialize_task_payload(blocked, history=history)
            )
        except Exception:
            pass
        try:
            # Mirror to UI tasks table if numeric id
            if parent_task_id.startswith("task:"):
                raw_num = parent_task_id.split("task:", 1)[1]
                if raw_num.isdigit():
                    from .db import set_task_status as _set_status

                    _set_status(int(raw_num), "blocked")
        except Exception:
            pass
        await _notify_room(
            "pm",
            f"Reached PM_TEST_ITR_LIMIT={limit} for {parent_task_id}; "
            "parent task set to BLOCKED. No further auto follow-ups will be created.",
        )
        await _notify_room(
            "pm",
            (
                "Iteration cap reached; PM/DEV generation halted for this task. "
                "To proceed, reopen the task or create a new integration task."
            ),
        )
        # Set a PM flag to suppress further PM generations for this task until reopened.
        try:
            from .db import set_setting as _set_setting

            _set_setting("pm", "pm_block_agent", "1")
        except Exception:
            pass
        return

    next_itr = current_itr + 1
    # Prefer an explicit DEV target if present; fall back to default "dev" when
    # the parent was an integration task assigned to PM (assignee_room == "pm").
    dev_room_candidates: Sequence[str | None] = (
        meta.get("target_room"),
        meta.get("assignee_room"),
        record.assignee_room,
    )
    dev_room = next(
        (room for room in dev_room_candidates if room and room.strip().lower() != "pm"),
        "dev",
    )
    agent_label = record.assignee_label or meta.get("assignee_label") or "DEV"
    followup_reason = reason or record.detail or record.spec_snippet
    title = f"Fix integration findings for {parent_task_id} (iter {next_itr}/{limit})"
    detail_parts = [
        f"Goal: resolve PM integration findings for {parent_task_id}.",
        f"Assignee: {dev_room}",
    ]
    if followup_reason:
        detail_parts.append(f"PM notes: {followup_reason}")
    detail_parts.extend(
        [
            "Steps:",
            "1) Reproduce the reported integration issue(s).",
            "2) Apply fixes and rerun relevant checks "
            "(pytest tests/test_task_registry_mcp.py if available).",
            "3) Update the task via dev_task_update with status ready_for_review, "
            "a concise summary, and evidence (workspace_path).",
            "Acceptance: tests pass and PM confirms the fix.",
        ]
    )
    detail = "\n".join(detail_parts)
    parent_meta = record.metadata or {}
    followup_meta = {
        "pm_test_parent": parent_task_id,
        "parent_task": parent_task_id,
        "pm_test_itr": next_itr,
        "assignee_room": dev_room,
    }
    for key in (
        "workspace_path",
        "checks",
        "source_dev_room",
        "depends_on",
        "depends_on_rooms",
    ):
        if key in parent_meta:
            followup_meta[key] = parent_meta[key]

    try:
        from .db import add_single_task_with_meta, set_task_status

        new_id = add_single_task_with_meta(
            "pm",
            "pm-retest",
            title,
            detail,
            agent_label=agent_label,
            target_room=dev_room,
            status="in_progress",
        )
        set_task_status(new_id, "in_progress")
        new_task_id = f"task:{new_id}"
    except Exception as exc:
        await _notify_room("pm", f"Failed to create follow-up task: {exc}")
        return

    registry = get_task_registry()
    try:
        rec = registry.assign_task(
            task_id=new_task_id,
            dev_room=dev_room,
            summary=title,
            instructions=detail,
            pm_room="pm",
            assignee_label=agent_label,
            title=title,
            detail=detail,
            metadata=followup_meta,
        )
        # Persist updated iteration on parent so we stop at the limit.
        registry.create_or_update_task(
            parent_task_id,
            metadata={"pm_test_itr": next_itr},
        )
        history = registry.list_updates(new_task_id, limit=5)
        task_payload = _serialize_task_payload(rec, history=history)
        await _publish_task_registry_event("assigned", task_payload)
    except Exception as exc:
        await _notify_room("pm", f"Failed to assign follow-up task: {exc}")
        return

    # Nudge DEV with the new assignment and structured reminder.
    try:
        await _notify_room(
            dev_room,
            f"[{new_task_id}] {detail}",
        )
        await _enqueue_message(dev_room, f"[{new_task_id}] {detail}", role="pm-agent")
        await _enqueue_message(
            dev_room, _structured_status_reminder(new_task_id), role="pm-agent"
        )
    except Exception:
        pass
    return new_task_id


async def api_task_registry_get_state(request: Request) -> JSONResponse:
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse({"error": "invalid json"}, status_code=400)
    if not isinstance(payload, dict):
        return JSONResponse({"error": "invalid json"}, status_code=400)
    task_id = _strip_or_none(payload.get("task_id"))
    if not task_id:
        return JSONResponse({"error": "task_id required"}, status_code=422)
    # Simple per-task rate limit to discourage tight polling.
    if "_LAST_TASK_STATE_CALL" not in globals():
        globals()["_LAST_TASK_STATE_CALL"] = {}
    last_calls = globals()["_LAST_TASK_STATE_CALL"]
    now = time.time()
    last = last_calls.get(task_id)
    if last and now - last < 3.0:
        return JSONResponse(
            {
                "error": "rate_limited",
                "hint": "Use task_wait_for_state or wait a few seconds between polls.",
            },
            status_code=429,
        )
    last_calls[task_id] = now
    history_limit = _int_or_none(payload.get("history_limit")) or 3
    registry = get_task_registry()
    try:
        record = registry._record_for(task_id)  # type: ignore[attr-defined]
    except Exception:
        return JSONResponse({"error": f"unknown task '{task_id}'"}, status_code=404)
    try:
        maybe_record = await _auto_accept_if_checks_pass(task_id)
        if maybe_record:
            record = maybe_record
    except Exception:
        pass
    history = None
    if history_limit:
        history = registry.list_updates(task_id, limit=history_limit)
    task_payload = _serialize_task_payload(record, history=history)
    return JSONResponse({"task": task_payload})


async def api_task_registry_list_for_dev(request: Request) -> JSONResponse:
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse({"error": "invalid json"}, status_code=400)
    if not isinstance(payload, dict):
        return JSONResponse({"error": "invalid json"}, status_code=400)
    dev_room = _strip_or_none(payload.get("dev_room"))
    if not dev_room:
        return JSONResponse({"error": "dev_room required"}, status_code=422)
    states_raw = payload.get("states")
    states = None
    if states_raw:
        if isinstance(states_raw, (list, tuple)):
            states = [str(s).strip() for s in states_raw if str(s).strip()]
        elif isinstance(states_raw, str):
            states = [s.strip() for s in states_raw.split(",") if s.strip()]
        else:
            return JSONResponse(
                {"error": "states must be list or string"}, status_code=422
            )
    history_limit = _int_or_none(payload.get("history_limit")) or 3
    limit = _int_or_none(payload.get("limit"))
    registry = get_task_registry()
    records = registry.list_tasks(
        states=states,
        assignee_room=dev_room,
        limit=limit,
    )
    history_map: dict[str, Any] = {}
    if history_limit and records:
        history_map = registry.list_updates_for_tasks(
            [r.task_id for r in records], per_task_limit=history_limit
        )
    tasks_payload = [
        _serialize_task_payload(rec, history=history_map.get(rec.task_id))
        for rec in records
    ]
    return JSONResponse({"tasks": tasks_payload})


async def api_task_registry_mcp_health(request: Request) -> JSONResponse:
    return JSONResponse({"status": "ok"})


async def api_task_registry_heartbeat(request: Request) -> JSONResponse:
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse({"error": "invalid json"}, status_code=400)
    if not isinstance(payload, dict):
        return JSONResponse({"error": "invalid json"}, status_code=400)
    task_id = _strip_or_none(payload.get("task_id"))
    if not task_id:
        return JSONResponse({"error": "task_id required"}, status_code=422)
    history_limit = _int_or_none(payload.get("history_limit")) or 1
    registry = get_task_registry()
    try:
        record = registry._record_for(task_id)  # type: ignore[attr-defined]
    except Exception:
        return JSONResponse({"error": f"unknown task '{task_id}'"}, status_code=404)
    history = (
        registry.list_updates(task_id, limit=history_limit) if history_limit else []
    )
    last_seq = history[-1].seq if history else 0
    last_ts = (
        history[-1].created_ts
        if history
        else record.last_update_ts or record.updated_ts
    )
    payload_task = _serialize_task_payload(
        record,
        history=history if history_limit else None,
    )
    resume = {
        "last_seq": last_seq,
        "last_update_ts": last_ts,
        "state": record.state,
        "server_time": datetime.now(UTC).isoformat(),
    }
    return JSONResponse({"task": payload_task, "resume": resume})


async def api_copy_from_dev(request: Request) -> JSONResponse:
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse({"error": "invalid json"}, status_code=400)
    if not isinstance(payload, dict):
        return JSONResponse({"error": "invalid json"}, status_code=400)
    dev_room = _strip_or_none(payload.get("dev_room")) or "dev"
    source = _strip_or_none(payload.get("source_path"))
    if source:
        source = source.lstrip("/").lstrip("./")
        parts = source.split("/")
        if len(parts) >= 3 and parts[0] == "repos":
            source = "/".join(parts[2:])
    dest = _strip_or_none(payload.get("dest_path"))
    if not source or not dest:
        return JSONResponse(
            {"error": "source_path and dest_path required"}, status_code=422
        )
    try:
        from .db import get_agent as _get_agent

        agent_row = _get_agent(dev_room)
        if agent_row is None:
            agent = None
        elif hasattr(agent_row, "_mapping"):
            agent = agent_row._mapping
        else:
            agent = agent_row if isinstance(agent_row, Mapping) else None
    except Exception:
        agent = None
    if not agent or not agent.get("path"):
        return JSONResponse(
            {"error": f"Unknown dev agent '{dev_room}'"}, status_code=404
        )
    dev_base = Path(agent["path"]).expanduser().resolve()
    try:
        assert_dev_repo_scope(dev_room, str(dev_base))
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=403)
    src_path = (dev_base / source).resolve()
    if not str(src_path).startswith(str(dev_base)):
        return JSONResponse(
            {"error": "source_path escapes dev workspace"}, status_code=403
        )

    pm_workspace = _pm_workspace_path()
    if not pm_workspace:
        ws_path = ensure_pm_workspace("pm", "PM Agent")
        pm_workspace = Path(ws_path).resolve()
    dest_path = (pm_workspace / dest).resolve()
    if not str(dest_path).startswith(str(pm_workspace)):
        return JSONResponse(
            {"error": "dest_path escapes PM workspace"}, status_code=403
        )

    overwrite = bool(payload.get("overwrite", True))

    def _copy_sync() -> dict[str, Any]:
        import shutil

        dest_path.parent.mkdir(parents=True, exist_ok=True)
        if src_path.is_dir():
            if dest_path.exists() and not overwrite:
                raise FileExistsError("destination exists")
            shutil.copytree(src_path, dest_path, dirs_exist_ok=True)
            return {
                "copied": "directory",
                "source": str(src_path),
                "destination": str(dest_path),
            }
        if dest_path.exists() and dest_path.is_dir():
            target = dest_path / src_path.name
        else:
            target = dest_path
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_path, target)
        return {
            "copied": "file",
            "source": str(src_path),
            "destination": str(target),
        }

    try:
        result = await run_in_threadpool(_copy_sync)
    except FileExistsError:
        return JSONResponse(
            {"error": "destination exists and overwrite is false"}, status_code=409
        )
    except FileNotFoundError:
        return JSONResponse({"error": "source missing"}, status_code=404)
    except PermissionError:
        return JSONResponse({"error": "permission denied"}, status_code=403)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=500)
    return JSONResponse(result)


async def api_dev_publish_artifacts(request: Request) -> JSONResponse:
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse({"error": "invalid json"}, status_code=400)
    if not isinstance(payload, dict):
        return JSONResponse({"error": "invalid json"}, status_code=400)
    task_id = _strip_or_none(payload.get("task_id"))
    if not task_id:
        return JSONResponse({"error": "task_id required"}, status_code=422)
    raw_paths = payload.get("paths")
    if not isinstance(raw_paths, (list, tuple)):
        return JSONResponse({"error": "paths must be a list"}, status_code=422)
    paths = [str(p).strip() for p in raw_paths if str(p).strip()]
    if not paths:
        return JSONResponse({"error": "paths must not be empty"}, status_code=422)
    dev_room = _strip_or_none(payload.get("dev_room")) or "dev"
    dest_prefix_raw = _strip_or_none(payload.get("dest_prefix"))
    dest_prefix = dest_prefix_raw or f"review/{task_id}/"
    overwrite = bool(payload.get("overwrite", True))

    try:
        from .db import get_agent as _get_agent

        agent_row = _get_agent(dev_room)
        if agent_row is None:
            agent = None
        elif hasattr(agent_row, "_mapping"):
            agent = agent_row._mapping
        elif isinstance(agent_row, Mapping):
            agent = agent_row
        else:
            agent = None
    except Exception:
        agent = None
    if not agent or not agent.get("path"):
        return JSONResponse(
            {"error": f"Unknown dev agent '{dev_room}'"}, status_code=404
        )
    dev_base = Path(agent["path"]).expanduser().resolve()
    pm_workspace = _pm_workspace_path()
    if not pm_workspace:
        ws_path = ensure_pm_workspace("pm", "PM Agent")
        pm_workspace = Path(ws_path).resolve()
    dest_root = (pm_workspace / dest_prefix.strip("/")).resolve()
    if not str(dest_root).startswith(str(pm_workspace)):
        return JSONResponse(
            {"error": "dest_prefix escapes PM workspace"}, status_code=403
        )
    dest_root.mkdir(parents=True, exist_ok=True)

    results: list[dict[str, Any]] = []
    copied = 0
    failed = 0

    for rel_path in paths:
        src_path = (dev_base / rel_path).resolve()
        if not str(src_path).startswith(str(dev_base)):
            failed += 1
            results.append(
                {"path": rel_path, "status": "error", "error": "path escapes dev"}
            )
            continue
        if not src_path.exists():
            failed += 1
            results.append(
                {"path": rel_path, "status": "error", "error": "source missing"}
            )
            continue
        dest_path = (dest_root / rel_path).resolve()
        if not str(dest_path).startswith(str(pm_workspace)):
            failed += 1
            results.append(
                {"path": rel_path, "status": "error", "error": "dest escapes PM"}
            )
            continue

        def _copy_sync() -> dict[str, str]:
            import shutil

            if src_path.is_dir():
                if dest_path.exists() and not overwrite:
                    raise FileExistsError("destination exists")
                shutil.copytree(src_path, dest_path, dirs_exist_ok=overwrite)
                return {"kind": "directory", "destination": str(dest_path)}
            if dest_path.exists() and dest_path.is_dir():
                target = dest_path / src_path.name
            else:
                target = dest_path
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_path, target)
            return {"kind": "file", "destination": str(target)}

        try:
            result = await run_in_threadpool(_copy_sync)
            copied += 1
            results.append(
                {
                    "path": rel_path,
                    "status": "ok",
                    "copied": result.get("kind"),
                    "destination": result.get("destination"),
                }
            )
        except FileExistsError:
            failed += 1
            results.append(
                {
                    "path": rel_path,
                    "status": "error",
                    "error": "destination exists and overwrite is false",
                }
            )
        except Exception as exc:
            failed += 1
            results.append({"path": rel_path, "status": "error", "error": str(exc)})

    payload_prefix = "/".join(Path(dest_root).resolve().relative_to(pm_workspace).parts)
    return JSONResponse(
        {
            "task_id": task_id,
            "dev_room": dev_room,
            "dest_prefix": payload_prefix,
            "copied": copied,
            "failed": failed,
            "results": results,
        }
    )


async def ui_task_registry_panel(request: Request) -> HTMLResponse:
    registry = get_task_registry()
    limit = _int_or_none(request.query_params.get("limit")) or 25
    states = None
    state_filter = _strip_or_none(request.query_params.get("state"))
    if state_filter:
        states = [state_filter]
    assignee = _strip_or_none(request.query_params.get("assignee"))
    per_history = _int_or_none(request.query_params.get("history")) or 3
    records = registry.list_tasks(
        states=states,
        assignee_room=assignee,
        limit=limit,
        order_by="updated_ts DESC",
    )
    history_map = registry.list_updates_for_tasks(
        [r.task_id for r in records], per_task_limit=per_history
    )
    tasks_payload = [
        _serialize_task_payload(rec, history=history_map.get(rec.task_id))
        for rec in records
    ]
    return TEMPLATES.TemplateResponse(
        "partials/_task_registry.html",
        {
            "request": request,
            "tasks": tasks_payload,
            "per_history": per_history,
            "limit": limit,
            "state_filter": state_filter,
            "assignee": assignee,
        },
    )


def _sse_data(obj: dict) -> str:
    return "data: " + json.dumps(obj, separators=(",", ":")) + "\n\n"


def _chunk_text(text: str, size: int = PREVIEW_CHUNK_SIZE) -> Iterable[str]:
    if size <= 0:
        size = PREVIEW_CHUNK_SIZE
    for idx in range(0, len(text), size):
        yield text[idx : idx + size]


def _read_limited_bytes(path: Path, limit: int) -> Tuple[bytes, bool]:
    max_bytes = max(0, limit)
    with path.open("rb") as handle:
        data = handle.read(max_bytes + 1)
    if max_bytes == 0:
        return data, False
    truncated = len(data) > max_bytes
    return data[:max_bytes], truncated


def _event_payload_to_text(data: Any) -> str:
    if isinstance(data, str):
        return data.strip()
    if isinstance(data, dict):
        for key in ("text", "message", "detail", "error"):
            val = data.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
        parts: list[str] = []
        for key in ("type", "phase", "name", "id"):
            val = data.get(key)
            if isinstance(val, str) and val.strip():
                parts.append(val.strip())
        cmd = data.get("command") or data.get("cmd")
        if isinstance(cmd, str) and cmd.strip():
            parts.append(cmd.strip())
        summary = data.get("summary") or data.get("info")
        if isinstance(summary, str) and summary.strip():
            parts.append(summary.strip())
        if parts:
            return " • ".join(parts)
        try:
            return json.dumps(data, ensure_ascii=False)
        except Exception:
            return str(data)
    if data is None:
        return ""
    return str(data)


def _normalize_event_text(evt: dict[str, Any]) -> str:
    for key in ("text", "message"):
        val = evt.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    data = evt.get("data")
    if data is not None:
        text = _event_payload_to_text(data)
        if text:
            return text
    code = evt.get("code")
    if code not in (None, ""):
        return f"exit code: {code}"
    fallback = {
        k: v for k, v in evt.items() if k not in {"type", "text", "message", "data"}
    }
    if fallback:
        try:
            return json.dumps(fallback, ensure_ascii=False)
        except Exception:
            return str(fallback)
    return ""


def _format_timeline_event_text(event_type: str | None, text: Any) -> str:
    if isinstance(text, str):
        stripped = text.strip()
        if not stripped:
            return ""
        if stripped.startswith("{") and stripped.endswith("}"):
            try:
                data = json.loads(stripped)
            except Exception:
                return stripped
            payload: dict[str, Any]
            if isinstance(data, dict):
                payload = dict(data)
            else:
                payload = {"data": data}
            if event_type and "type" not in payload:
                payload["type"] = event_type
            normalized = _normalize_event_text(payload)
            return normalized or stripped
        return stripped
    if isinstance(text, dict):
        payload = dict(text)
        if event_type and "type" not in payload:
            payload["type"] = event_type
        return _normalize_event_text(payload)
    return _event_payload_to_text(text)


def _append_transcript(room: str, record: dict) -> None:
    path = TRANSCRIPTS_DIR / f"{room}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


async def _publish_event(room: str, evt: dict) -> None:
    payload = dict(evt)
    etype = payload.get("type")
    text_for_storage: str | None = None
    skip_storage = False
    if etype and etype not in {
        "token",
        "reasoning",
        "agent_message",
        "command_execution",
    }:
        text_for_storage = _normalize_event_text(payload) or None
        if text_for_storage and not isinstance(payload.get("text"), str):
            payload["text"] = text_for_storage
        if etype == "log":
            normalized = text_for_storage.strip().lower() if text_for_storage else ""
            if normalized == "turn started":
                skip_storage = True
        if not skip_storage:
            add_event(room, etype, text_for_storage)
    if LOG_EVENTS:
        try:
            path = EVENTS_DIR / f"{room}.jsonl"
            path.parent.mkdir(parents=True, exist_ok=True)
            rec = {
                "ts": datetime.now(UTC).isoformat(),
                "room": room,
                "event": payload,
            }
            with path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except Exception:
            pass
    await broadcast.publish(room, payload)


async def _publish_task_registry_event(
    event: str, task_payload: dict[str, Any]
) -> None:
    await broadcast.publish(
        TASK_STREAM_ROOM,
        {
            "type": "task_registry",
            "event": event,
            "task": task_payload,
        },
    )


async def _safely_mark_done(
    src_room: str, task_id: int | None, msg_text: str | None
) -> int | None:
    """Best-effort: mark the active task for a src room as done.

    - Prefer the explicit ``task_id`` when provided.
    - Else, if exactly one in-progress task targets ``src_room``, mark that.
    - Else, when ``AUTO_CLOSE_ON_DONE`` is enabled, mark the oldest
      in‑progress task for ``src_room``.
    Returns the task id that was marked done, or ``None`` on failure.
    """
    try:
        from .db import list_tasks as _list_tasks
        from .db import set_task_output as _set_out
        from .db import set_task_status as _set_status

        chosen: int | None = task_id if isinstance(task_id, int) else None
        if chosen is None:
            try:
                in_prog = [
                    t
                    for t in _list_tasks("pm")
                    if t["status"] == "in_progress"
                    and ((t["target_room"] or "dev")) == src_room
                ]
            except Exception:
                in_prog = []
            if len(in_prog) == 1:
                try:
                    chosen = int(in_prog[0]["id"])
                except Exception:
                    chosen = None
        if chosen is not None:
            try:
                _set_status(int(chosen), "done")
                if isinstance(msg_text, str):
                    try:
                        _set_out(int(chosen), msg_text)
                    except Exception:
                        pass
                return int(chosen)
            except Exception:
                # fall through to optional auto-close
                pass
        # Optional: auto-close oldest in-progress for this room
        if _auto_close_done_enabled():
            try:
                in_prog = [
                    t
                    for t in _list_tasks("pm")
                    if t["status"] == "in_progress"
                    and ((t["target_room"] or "dev")) == src_room
                ]
                if in_prog:
                    oldest = int(in_prog[0]["id"])
                    _set_status(oldest, "done")
                    if isinstance(msg_text, str):
                        try:
                            _set_out(oldest, msg_text)
                        except Exception:
                            pass
                    # Visibility: record explicit fallback close in PM log
                    try:
                        await _publish_event(
                            "pm",
                            {
                                "type": "log",
                                "text": (
                                    f"orchestrator: auto-closed task {oldest} for "
                                    f"{src_room} (fallback)"
                                ),
                            },
                        )
                    except Exception:
                        pass
                    return oldest
            except Exception:
                pass
    except Exception:
        # Non-fatal: mirror flow should still conclude
        pass
    return None


async def _mirror_turn_to_pm(
    src_room: str,
    *,
    task_id: int | None = None,
    label: str | None = None,
    on_done=None,
) -> None:
    """Mirror a single turn from src_room into PM and optionally close a task.

    Streams events from the source room until a 'done' or 'error' event is seen,
    mirroring reasoning and agent_message chunks to the PM room. On completion,
    marks the task (if provided) and invokes on_done callback.
    """
    from .db import last_message as _last_msg
    from .db import set_task_status as _set_status

    prefix = f"[{label}] " if label else ""

    last_agent_text: str | None = None

    try:
        async for evt in broadcast.stream(src_room):
            et = evt.get("type")
            if et in {"reasoning", "agent_message"}:
                text = evt.get("text", "")
                if text:
                    if et == "agent_message":
                        last_agent_text = text
                    await _publish_event("pm", {"type": et, "text": f"{prefix}{text}"})
                # If the agent message already contains a done token, synthesize a done
                if et == "agent_message" and isinstance(text, str):
                    low = text.lower()
                    if "[task:" in low and "done" in low:
                        # Belt-and-suspenders: mark completion immediately using
                        # the ack in the agent message, without waiting for a
                        # separate 'done' event from the provider.
                        resolved = await _safely_mark_done(src_room, task_id, text)
                        await _publish_event(
                            "pm", {"type": "log", "text": f"{prefix}done".strip()}
                        )
                        await _publish_event("pm", {"type": "done"})
                        if on_done:
                            try:
                                await on_done(resolved)
                            except Exception:
                                pass
                        return
            elif et == "error":
                msg = evt.get("text")
                await _publish_event(
                    "pm",
                    {"type": "error", "text": f"{prefix}{msg}" if msg else msg},
                )
                if task_id is not None:
                    try:
                        _set_status(int(task_id), "failed", err=str(msg or "error"))
                    except Exception:
                        pass
                if on_done:
                    try:
                        await on_done(task_id)
                    except Exception:
                        pass
                return
            elif et == "done":
                inferred_id = task_id
                last = _last_msg(src_room)
                msg_text = last_agent_text or (
                    last["message"] if last else None
                )  # type: ignore[index]

                # Require an explicit ack token whenever we know the task id.
                token_ok = False
                # Prefer a token from this turn's agent_message; if none,
                # fall back to the latest stored message text for the room.
                token_source = None
                if isinstance(last_agent_text, str):
                    token_source = last_agent_text
                elif isinstance(msg_text, str):
                    token_source = msg_text
                if inferred_id is not None and isinstance(token_source, str):
                    patt = rf"\[task:{inferred_id}\].*(done|completed|ok)"
                    token_ok = re.search(patt, token_source, re.I) is not None

                if inferred_id is not None and not token_ok:
                    try:
                        _set_status(
                            int(inferred_id), "retry", err="missing [task:N] done token"
                        )
                    except Exception:
                        pass
                    await _publish_event(
                        "pm",
                        {
                            "type": "log",
                            "text": (
                                f"{prefix}ignored done (missing [task:{inferred_id}] "
                                "token); asked DEV to confirm"
                            ).strip(),
                        },
                    )
                    await _enqueue_message(
                        src_room,
                        (
                            f"[task:{inferred_id}] Please confirm completion and "
                            f"include '[task:{inferred_id}] done' plus a one-line "
                            "summary."
                        ),
                        role="pm-agent",
                    )
                    if on_done:
                        try:
                            await on_done(inferred_id)
                        except Exception:
                            pass
                    return

                # Attempt to mark completion robustly and emit PM events.
                resolved = await _safely_mark_done(src_room, inferred_id, msg_text)
                await _publish_event(
                    "pm", {"type": "log", "text": f"{prefix}done".strip()}
                )
                await _publish_event("pm", {"type": "done"})
                if on_done:
                    try:
                        await on_done(resolved)
                    except Exception:
                        pass
                return
    finally:
        # If the stream ended without a decisive status, request retry.
        if task_id is not None:
            try:
                from .db import get_task as _get_task
                from .db import set_task_status as _set_status

                current = _get_task(int(task_id))
                if current and current.get("status") == "in_progress":
                    _set_status(
                        int(task_id),
                        "retry",
                        err="mirror ended without done token",
                    )
            except Exception:
                pass


async def _on_task_done(_: int | None = None) -> None:
    dispatched = await pm_dispatch_ready(
        _enqueue_message, "pm", on_dispatch=_on_task_dispatch
    )
    if not dispatched:
        try:
            from .db import tasks_counts as _counts

            counts = _counts("pm")
            pending = (
                counts.get("todo", 0)
                + counts.get("retry", 0)
                + counts.get("in_progress", 0)
            )
            if pending == 0:
                await pm_final_summary(_enqueue_message, "pm")
        except Exception:
            pass


async def _on_task_dispatch(task: dict) -> None:
    target_room = task.get("target_room") or "dev"
    label = task.get("agent_label")
    if target_room == "pm":
        # Integration tasks stay in PM; nothing to mirror
        return
    asyncio.create_task(
        _mirror_turn_to_pm(
            target_room,
            task_id=task.get("id"),
            label=label,
            on_done=_on_task_done,
        )
    )


async def _fanout_pm_lines(message: str) -> bool:
    """Route multi-line PM message to multiple agents.

    Expects lines like "DEV1: /status"; requires >=2 matching lines to avoid
    accidental triggers. Unknown labels are logged and skipped.
    """

    lines = [ln.strip() for ln in message.splitlines() if ln.strip()]
    if len(lines) < 2:
        return False
    parsed: list[tuple[str, str]] = []
    for line in lines:
        m = _FANOUT_RE.match(line)
        if not m:
            return False
        parsed.append((m.group(1), m.group(2)))

    from .db import list_agents as _list_agents

    agents = _list_agents()
    sent = 0
    missing: list[str] = []
    for label, body in parsed:
        lname = label.strip().lower()
        target_room: str | None = None
        for a in agents:
            if (a["room"] or "").lower() == lname:
                target_room = a["room"]
                break
        if not target_room:
            matches = [a for a in agents if (a["label"] or "").strip().lower() == lname]
            if len(matches) == 1:
                target_room = matches[0]["room"]
        if not target_room:
            missing.append(label)
            continue
        await _publish_event(
            "pm",
            {
                "type": "status",
                "phase": "queued",
                "text": f"fanout -> {target_room}",
            },
        )
        asyncio.create_task(_mirror_turn_to_pm(target_room, label=label))
        await _enqueue_message(target_room, body, role="pm-agent")
        sent += 1

    if missing:
        await _publish_event(
            "pm",
            {"type": "log", "text": f"fanout skipped: {', '.join(missing)}"},
        )
    if sent:
        await _publish_event(
            "pm",
            {"type": "log", "text": f"fanout sent {sent} line(s)"},
        )
    return sent > 0


def _normalize_approval_value(value: str | None) -> str | None:
    if not value:
        return None
    normalized = value.strip().lower()
    if not normalized:
        return None
    alias_map = {
        # Always prompt for approval
        "untrusted": "untrusted",
        "always": "untrusted",
        "all": "untrusted",
        "ask-always": "untrusted",
        # Prompt on specific request types
        "onrequest": "on-request",
        "on-request": "on-request",
        "request": "on-request",
        "ask": "on-request",
        "prompt": "on-request",
        # Prompt only on failures that need escalation
        "onfailure": "on-failure",
        "on-failure": "on-failure",
        "failure": "on-failure",
        # Never prompt; auto-approve
        "never": "never",
        "deny": "never",
        # Historical/ambiguous alias: treat as default behavior
        "auto": "on-request",
    }
    if normalized in alias_map:
        return alias_map[normalized]
    return None


def _parse_optional_bool(value: str | None) -> bool | None:
    if value is None:
        return None
    normalized = value.strip().lower()
    if not normalized:
        return None
    if normalized in {"1", "true", "on", "yes"}:
        return True
    if normalized in {"0", "false", "off", "no"}:
        return False
    return None


async def _maybe_handle_local_codex_command(
    room: str, message: str, provider: str | None = None
) -> bool:
    cleaned = (message or "").strip()
    if not cleaned.startswith("/"):
        return False
    parts = cleaned[1:].split(None, 1)
    if not parts:
        return False
    command = parts[0].lower()
    argument = parts[1].strip() if len(parts) > 1 else ""

    from .db import get_setting as _get_setting
    from .db import set_setting as _set_setting

    provider_value = _normalize_provider(provider or _get_setting(room, "provider"))

    if command == "mcp":
        subcommand = argument.strip().lower() or "list"
        if subcommand != "list":
            await _publish_event(
                room,
                {
                    "type": "log",
                    "text": "Only `/mcp list` is supported right now.",
                },
            )
            return True
        summary = await _codex_mcp_list_summary()
        await _publish_event(
            room,
            {
                "type": "log",
                "text": summary,
            },
        )
        return True

    if command == "model":
        if not argument:
            current = _get_setting(room, "codex_model") or _default_codex_model()
            allowed_display = ", ".join(CODEX_ALLOWED_MODELS)
            await _publish_event(
                room,
                {
                    "type": "log",
                    "text": (
                        "codex model: "
                        f"{current}. Use `/model <name>` to change; allowed: "
                        f"{allowed_display}"
                    ),
                },
            )
            return True
        desired = argument.strip()
        canonical = _CODEX_ALLOWED_LOOKUP.get(desired.lower())
        if not canonical:
            allowed_display = ", ".join(CODEX_ALLOWED_MODELS)
            await _publish_event(
                room,
                {
                    "type": "log",
                    "text": f"Unknown model. Allowed models: {allowed_display}",
                },
            )
            return True
        _set_setting(room, "codex_model", canonical)
        await _publish_event(
            room,
            {
                "type": "log",
                "text": f"codex model set to {canonical}. Applies to the next turn.",
            },
        )
        return True

    if command in {"approvals", "approval", "approvalpolicy"}:
        if not argument:
            current = (
                _get_setting(room, "codex_approval_policy") or _default_codex_approval()
            )
            await _publish_event(
                room,
                {
                    "type": "log",
                    "text": (
                        "codex approval policy: "
                        f"{current}. Options: untrusted, on-request, on-failure, "
                        "never. Run `/approvals <option>` to change."
                    ),
                },
            )
            return True
        normalized = _normalize_approval_value(argument)
        if not normalized:
            await _publish_event(
                room,
                {
                    "type": "log",
                    "text": (
                        "Unknown approval policy. Choose one of: untrusted, "
                        "on-request, on-failure, never."
                    ),
                },
            )
            return True
        _set_setting(room, "codex_approval_policy", normalized)
        await _publish_event(
            room,
            {
                "type": "log",
                "text": f"codex approval policy set to {normalized}.",
            },
        )
        return True

    if command in {"sandbox", "mode"}:
        allowed = {"workspace-write", "read-only", "danger-full-access"}
        if not argument:
            current = (
                _get_setting(room, "codex_sandbox_mode") or _default_codex_sandbox()
            )
            await _publish_event(
                room,
                {
                    "type": "log",
                    "text": (
                        "codex sandbox mode: "
                        f"{current}. Options: workspace-write, read-only, "
                        "danger-full-access."
                    ),
                },
            )
            return True
        normalized = argument.strip().lower()
        if normalized not in allowed:
            await _publish_event(
                room,
                {
                    "type": "log",
                    "text": (
                        "Unknown sandbox mode. Choose workspace-write, read-only, "
                        "or danger-full-access."
                    ),
                },
            )
            return True
        _set_setting(room, "codex_sandbox_mode", normalized)
        await _publish_event(
            room,
            {
                "type": "log",
                "text": f"codex sandbox mode set to {normalized}.",
            },
        )
        return True

    if command in {"network", "net"}:
        if not argument:
            current = _parse_optional_bool(_get_setting(room, "codex_network_access"))
            if current is None:
                current = _default_codex_network_access()
            label = "enabled" if current else "disabled"
            await _publish_event(
                room,
                {
                    "type": "log",
                    "text": (
                        f"codex network access is {label}. Use `/network on` "
                        "or `/network off` to change."
                    ),
                },
            )
            return True
        desired = _parse_optional_bool(argument)
        if desired is None:
            await _publish_event(
                room,
                {
                    "type": "log",
                    "text": "Unknown network option. Use on/off, true/false, yes/no.",
                },
            )
            return True
        _set_setting(room, "codex_network_access", "1" if desired else "0")
        await _publish_event(
            room,
            {
                "type": "log",
                "text": (
                    "codex network access set to "
                    f"{'enabled' if desired else 'disabled'}."
                ),
            },
        )
        return True

    if command == "status":
        from .db import get_agent as _get_agent

        agent = _get_agent(room)
        workspace = None
        if agent:
            try:
                workspace = _resolve_agent_path(agent["path"])
            except Exception:
                workspace = None
        model = _get_setting(room, "codex_model") or _default_codex_model()
        approval = (
            _get_setting(room, "codex_approval_policy") or _default_codex_approval()
        )
        sandbox = _get_setting(room, "codex_sandbox_mode") or _default_codex_sandbox()
        network = _parse_optional_bool(_get_setting(room, "codex_network_access"))
        if network is None:
            network = _default_codex_network_access()
        thread_key = (
            "codex_local_thread_id"
            if provider_value == "codex-local"
            else "codex_thread_id"
        )
        thread_id = _get_setting(room, thread_key) or "—"
        # additional local-only settings
        profile = _get_setting(room, "codex_profile")
        include_plan = _parse_optional_bool(_get_setting(room, "codex_include_plan"))
        full_auto = _parse_optional_bool(_get_setting(room, "codex_full_auto"))
        if full_auto is None:
            full_auto = _default_full_auto(provider_value)
        danger = _parse_optional_bool(_get_setting(room, "codex_danger_bypass"))
        try:
            cfg_raw = _get_setting(room, "codex_config_overrides") or "[]"
            cfg_list = json.loads(cfg_raw)
            cfg_count = len(cfg_list) if isinstance(cfg_list, list) else 0
        except Exception:
            cfg_count = 0
        lines = [
            "codex status:",
            f"- Provider: {provider_value}",
            f"- Model: {model}",
            f"- Approval: {approval}",
            f"- Sandbox: {sandbox}",
            f"- Network: {'enabled' if network else 'disabled'}",
            f"- Thread: {thread_id}",
        ]
        if workspace:
            lines.append(f"- Workspace: {workspace}")

        # Show all codex-local toggles even when unset so users get a full snapshot
        lines.append(f"- Profile: {profile or '—'}")
        plan_label = (
            "on"
            if include_plan
            else "off"
            if include_plan is not None
            else "auto (pm handoffs on)"
        )
        lines.append(f"- Plan Tool: {plan_label}")
        lines.append(
            f"- Full-auto: {'on' if full_auto else 'off'}"
            if full_auto is not None
            else "- Full-auto: off"
        )
        lines.append(
            f"- Danger bypass: {'on' if danger else 'off'}"
            if danger is not None
            else "- Danger bypass: off"
        )
        lines.append(f"- Config overrides: {cfg_count}")
        await _publish_event(
            room,
            {
                "type": "log",
                "text": "\n".join(lines),
            },
        )
        return True

    if command == "profile":
        if not argument:
            from .db import get_setting as _get

            cur = _get(room, "codex_profile") or "—"
            await _publish_event(
                room,
                {
                    "type": "log",
                    "text": f"codex profile: {cur}. Use `/profile <name>`.",
                },
            )
            return True
        _set_setting(room, "codex_profile", argument.strip())
        await _publish_event(
            room,
            {"type": "log", "text": f"codex profile set to {argument.strip()}."},
        )
        return True

    if command == "plan":
        desired = _parse_optional_bool(argument)
        if desired is None:
            cur = _parse_optional_bool(_get_setting(room, "codex_include_plan"))
            label = "on" if cur else "off"
            await _publish_event(
                room,
                {
                    "type": "log",
                    "text": f"plan tool is {label}. Use `/plan on|off`.",
                },
            )
            return True
        _set_setting(room, "codex_include_plan", "1" if desired else "0")
        await _publish_event(
            room,
            {
                "type": "log",
                "text": f"plan tool {'enabled' if desired else 'disabled'}.",
            },
        )
        return True

    if command in {"full-auto", "fullauto"}:
        desired = _parse_optional_bool(argument)
        if desired is None:
            cur = _parse_optional_bool(_get_setting(room, "codex_full_auto"))
            label = "on" if cur else "off"
            await _publish_event(
                room,
                {
                    "type": "log",
                    "text": f"full-auto is {label}. Use `/full-auto on|off`.",
                },
            )
            return True
        _set_setting(room, "codex_full_auto", "1" if desired else "0")
        await _publish_event(
            room,
            {
                "type": "log",
                "text": f"full-auto {'enabled' if desired else 'disabled'}.",
            },
        )
        return True

    if command == "danger":
        arg = argument.strip().lower()
        if arg in {"", "status"}:
            cur = _parse_optional_bool(_get_setting(room, "codex_danger_bypass"))
            label = "on" if cur else "off"
            await _publish_event(
                room,
                {
                    "type": "log",
                    "text": (
                        f"danger bypass is {label}. Use `/danger on`, then "
                        "`/danger confirm` to enable. Use `/danger off` to "
                        "disable."
                    ),
                },
            )
            return True
        if arg == "on":
            _set_setting(room, "codex_danger_pending", "1")
            await _publish_event(
                room,
                {
                    "type": "log",
                    "text": ("Danger mode requested. Run `/danger confirm` to enable."),
                },
            )
            return True
        if arg == "confirm":
            pending = _get_setting(room, "codex_danger_pending") == "1"
            if not pending:
                await _publish_event(
                    room,
                    {
                        "type": "log",
                        "text": "No pending danger request. Run `/danger on` first.",
                    },
                )
                return True
            _set_setting(room, "codex_danger_bypass", "1")
            _set_setting(room, "codex_danger_pending", "0")
            await _publish_event(
                room,
                {"type": "log", "text": "Danger bypass enabled for this room."},
            )
            return True
        if arg == "off":
            _set_setting(room, "codex_danger_bypass", "0")
            _set_setting(room, "codex_danger_pending", "0")
            await _publish_event(
                room, {"type": "log", "text": "Danger bypass disabled."}
            )
            return True
        await _publish_event(
            room,
            {
                "type": "log",
                "text": "Usage: /danger <on|off|confirm>",
            },
        )
        return True

    if command == "config":
        arg = argument.strip()
        if not arg:
            raw = _get_setting(room, "codex_config_overrides") or "[]"
            await _publish_event(
                room,
                {"type": "log", "text": f"config overrides: {raw}"},
            )
            return True
        if arg in {"--clear", "clear"}:
            _set_setting(room, "codex_config_overrides", "[]")
            await _publish_event(
                room,
                {"type": "log", "text": "config overrides cleared."},
            )
            return True
        items = [t for t in arg.split() if "=" in t]
        if not items:
            await _publish_event(
                room,
                {
                    "type": "log",
                    "text": ("Usage: /config k=v [k=v ...] or /config --clear"),
                },
            )
            return True
        try:
            data = json.dumps(items, ensure_ascii=False)
        except Exception:
            data = "[]"
        _set_setting(room, "codex_config_overrides", data)
        await _publish_event(
            room,
            {
                "type": "log",
                "text": f"config overrides set ({len(items)} entries).",
            },
        )
        return True

    if command == "task":
        # Create a single task from free text and dispatch to DEV via orchestrator
        from .db import add_tasks as _add_tasks
        from .db import set_setting as _set_setting
        from .pm_orchestrator import next_and_dispatch as _next_and_dispatch

        detail = argument.strip()
        if not detail:
            await _publish_event(
                room,
                {
                    "type": "log",
                    "text": "Usage: /task <title and detail>",
                },
            )
            return True
        # Title: first sentence/line (max 80 chars)
        first = detail.splitlines()[0].split(".")[0].strip() or detail[:80].strip()
        title = first[:80]
        _add_tasks(room, source_doc="adhoc", items=[{"title": title, "detail": detail}])
        _set_setting(room, "pm_run_schema", "legacy")
        _set_setting(room, "pm_active", "1")
        # Immediately dispatch the next pending task
        nid = await _next_and_dispatch(_enqueue_message, room)
        if nid is None:
            await _publish_event(
                room, {"type": "log", "text": "No pending tasks to dispatch."}
            )
        return True

    if command == "init":
        # Syntax: /init [pm|dev|<path>] [force]
        arg = argument.strip()
        force = False
        target: str | None = None
        custom_path: str | None = None
        if arg:
            tokens = arg.split()
            for tok in tokens:
                t = tok.strip()
                if not t:
                    continue
                if t.lower() in {"force", "--force", "-f"}:
                    force = True
                elif t.lower() in {"pm", "dev"}:
                    target = t.lower()
                else:
                    custom_path = t
        path, created, info = create_agents_md_for_room(
            room, target=target, path=custom_path, force=force
        )
        where = f" at {path}" if path else ""
        if created:
            await _publish_event(
                room, {"type": "log", "text": f"AGENTS.md created{where}."}
            )
        else:
            await _publish_event(
                room,
                {"type": "log", "text": f"AGENTS.md not created{where}: {info}"},
            )
        return True

    return False


def _persist_message(
    room: str,
    message: str,
    role: str = "user",
    context: dict[str, Any] | None = None,
) -> None:
    """Persist a message to transcript/history without triggering agent work."""
    rec = {
        "ts": datetime.now(UTC).isoformat(),
        "room": room,
        "role": role,
        "message": message,
    }
    context_json: str | None = None
    if context:
        rec["context"] = context
        try:
            context_json = json.dumps(context, ensure_ascii=False)
        except Exception:
            context_json = None
    _append_transcript(room, rec)
    add_message(room, role, message, context=context_json)


async def _enqueue_message(
    room: str,
    message: str,
    role: str = "user",
    context: dict[str, Any] | None = None,
    already_persisted: bool = False,
) -> None:
    if not already_persisted:
        _persist_message(room, message, role=role, context=context)

    # PM agent: optionally forward to another agent based on PM message
    # Accept human-sent roles: 'user' (API) and 'you' (UI path)
    if room == "pm" and role in {"user", "you"}:
        # Multi-line fanout (DEV1: cmd \n TEST1: cmd)
        if await _fanout_pm_lines(message):
            return
        # Address any agent by name: "NAME: do X" where NAME matches room id or label
        trimmed = message.strip()
        colon = trimmed.find(":")
        if colon > 0:
            target_name = trimmed[:colon].strip()
            rest = trimmed[colon + 1 :].strip()
            if target_name and rest:
                from .db import list_agents as _list_agents

                rows = _list_agents(include_archived=True)
                target_room: str | None = None
                lname = target_name.lower()
                # try exact room id first
                for row in rows:
                    if (row["room"] or "").lower() == lname:
                        target_room = row["room"]
                        break
                if not target_room:
                    # try label match (case-insensitive)
                    candidates = [
                        r for r in rows if (r["label"] or "").strip().lower() == lname
                    ]
                    if len(candidates) == 1:
                        target_room = candidates[0]["room"]
                if target_room:
                    # Log forwarding
                    await _publish_event(
                        "pm",
                        {
                            "type": "status",
                            "phase": "queued",
                            "text": f"forwarded to {target_room}",
                        },
                    )
                    # Create an ad-hoc task in PM so it appears in the Tasks panel
                    from .db import add_single_task as _add_one
                    from .db import set_task_status as _set_status

                    first = (
                        rest.splitlines()[0].split(".")[0].strip() or rest[:80].strip()
                    )
                    title = first[:80]
                    tid = _add_one("pm", "addressed", title, rest)
                    _set_status(tid, "in_progress")
                    task_ref = _registry_task_id(tid)
                    if task_ref:
                        try:
                            registry = get_task_registry()
                            registry.assign_task(
                                task_id=task_ref,
                                dev_room=target_room,
                                summary=title,
                                instructions=rest,
                                pm_room="pm",
                                assignee_label=target_room,
                                title=title,
                                detail=rest,
                                spec_snippet=rest,
                                source_doc="addressed",
                            )
                        except TaskRegistryError as exc:
                            logger.debug(
                                "registry assign failed for manual forward %s: %s",
                                task_ref,
                                exc,
                            )

                    # Start mirroring first to capture the entire turn
                    asyncio.create_task(_mirror_turn_to_pm(target_room, task_id=tid))
                    # Then forward the instruction to the target agent
                    await _enqueue_message(target_room, rest, role="pm-agent")
                    return
                else:
                    # If no existing agent matched, create a DEV agent on the fly
                    # so addressed commands still flow (helpful in test/ephemeral runs).
                    from .db import add_agent as _add_agent

                    try:
                        target_room = _add_agent(
                            kind="dev",
                            room=target_name,
                            label=target_name,
                            path=".",
                        )
                        await _publish_event(
                            "pm",
                            {
                                "type": "status",
                                "phase": "queued",
                                "text": f"created agent {target_room} for forward",
                            },
                        )
                        await _enqueue_message(target_room, rest, role="pm-agent")
                        return
                    except Exception:
                        await _publish_event(
                            "pm",
                            {
                                "type": "log",
                                "text": f"No unique agent match for '{target_name}'.",
                            },
                        )
            elif target_name and not rest:
                await _publish_event(
                    "pm",
                    {
                        "type": "log",
                        "text": f"No instruction after '{target_name}:'.",
                    },
                )
        # Legacy forwarding: "/to-dev ..." or "DEV: ..." to the primary dev room
        pm_agent = PMAgent()
        fwd = await pm_agent.maybe_forward_to_dev(message)
        if fwd:
            from .db import agent_exists as _agent_exists

            if _agent_exists("dev"):
                await _enqueue_message("dev", fwd, role="pm-agent")
                await _publish_event("pm", {"type": "done"})
                return
            else:
                await _publish_event(
                    "pm",
                    {
                        "type": "log",
                        "text": "No DEV agent configured. Click '+' to add one.",
                    },
                )

    from .db import get_setting as _get_setting

    pname = _normalize_provider(_get_setting(room, "provider"))
    pm_blocked = _get_setting(room, "pm_block_agent")
    if room == "pm" and role == "pm-agent" and pm_blocked == "1":
        # Block active: skip generation entirely for PM commands.
        await _publish_event(
            room,
            {
                "type": "log",
                "text": "pm generation suppressed (cancel all active)",
            },
        )
        await _publish_event(room, {"type": "done"})
        return
    if room == "pm" and role in {"user", "you"} and pm_blocked == "1":
        from .db import set_setting as _set_setting

        # Clear block after next human message to resume normal flow.
        _set_setting(room, "pm_block_agent", "0")
        pm_blocked = "0"
    cleaned = message.strip()
    sys_prompt, user_prefix = _prompts_for_room(room)
    use_codex_api = pname == "codex-api"
    use_codex_local = pname == "codex-local"
    if use_codex_api or use_codex_local:
        # Require MCP only for codex-api; codex-local can run offline in tests.
        if use_codex_api and not _task_registry_mcp_preflight():
            await _publish_event(
                room,
                {
                    "type": "error",
                    "text": (
                        "task_registry MCP server is not available. "
                        "Run `python tools/task_registry_mcp_server.py --health` "
                        "and retry."
                    )
                    + (
                        f" (last error: {_MCP_PREFLIGHT_ERR})"
                        if _MCP_PREFLIGHT_ERR
                        else ""
                    ),
                },
            )
            await _publish_event(room, {"type": "done"})
            return
        # Only handle local slash commands for human/user input.
        # Forwarded PM instructions (role='pm-agent') should go to the adapter
        # so tests can observe the target room invocation and to keep behavior
        # consistent across addressed messages.
        if cleaned.startswith("/") and role != "pm-agent":
            handled_local = await _maybe_handle_local_codex_command(
                room, cleaned, provider=pname
            )
            if handled_local:
                await _publish_event(room, {"type": "done"})
                return
        client = get_codex_client() if use_codex_api else get_codex_local_client()
        from .db import get_agent as _get_agent
        from .db import set_setting as _set_setting

        agent = _get_agent(room)
        agent = _get_agent(room)
        if agent:
            if hasattr(agent, "_mapping"):
                data = agent._mapping
            elif isinstance(agent, Mapping):
                data = agent
            else:
                data = {
                    "room": agent[0] if len(agent) > 0 else None,
                    "kind": agent[1] if len(agent) > 1 else None,
                    "label": agent[2] if len(agent) > 2 else None,
                    "path": agent[3] if len(agent) > 3 else None,
                }
        else:
            data = None
        agent_path = _resolve_agent_path(data["path"]) if data else None
        # Room-scoped settings (apply to both codex-api and codex-local where relevant)
        codex_model = _get_setting(room, "codex_model")
        codex_approval = _get_setting(room, "codex_approval_policy")
        codex_sandbox = _get_setting(room, "codex_sandbox_mode")
        codex_network = _parse_optional_bool(_get_setting(room, "codex_network_access"))
        # Extended local options
        codex_profile = _get_setting(room, "codex_profile")
        codex_include_plan_tool = _parse_optional_bool(
            _get_setting(room, "codex_include_plan")
        )
        env_plan_enabled = _default_plan_tool_enabled()
        if codex_include_plan_tool is None:
            codex_include_plan_tool = env_plan_enabled
        elif not env_plan_enabled:
            codex_include_plan_tool = False
        codex_full_auto = _parse_optional_bool(_get_setting(room, "codex_full_auto"))
        if codex_full_auto is None:
            codex_full_auto = _default_full_auto(pname)
        codex_danger_bypass = _parse_optional_bool(
            _get_setting(room, "codex_danger_bypass")
        )
        # Default plan tool on for PM->DEV handoffs unless explicitly set
        if role == "pm-agent" and codex_include_plan_tool is None:
            codex_include_plan_tool = True
        try:
            cfg_raw = _get_setting(room, "codex_config_overrides") or "[]"
            codex_config = json.loads(cfg_raw) if cfg_raw else None
            if not isinstance(codex_config, list):
                codex_config = None
        except Exception:
            codex_config = None
        codex_prompt = cleaned[1:].strip() if cleaned.startswith("/") else cleaned
        if not codex_prompt:
            codex_prompt = cleaned

        if not codex_prompt:
            await _publish_event(
                room,
                {
                    "type": "error",
                    "text": "codex prompt required",
                },
            )
            await _publish_event(room, {"type": "done"})
            return

        thread_key = "codex_thread_id" if use_codex_api else "codex_local_thread_id"
        request_key = "codex_local_request_id" if use_codex_local else None
        thread_id = _get_setting(room, thread_key)
        if thread_id:
            _track_active_stream(room, thread_id=thread_id)

        # Fast-path for codex-local to avoid test flakiness/retries.
        if use_codex_local:
            cancel_ev = _cancel_event_for(room)
            workspace_path = agent_path
            if role == "pm-agent":
                pm_repo = _pm_repo_workspace_for_dev("dev")
                if pm_repo:
                    workspace_path = str(pm_repo)
            images_list: list[str] | None = None
            try:
                if context and isinstance(context, dict):
                    imgs = context.get("images")
                    if isinstance(imgs, list):
                        images_list = [
                            str(it.get("path")).strip()
                            for it in imgs
                            if isinstance(it, dict) and str(it.get("path")).strip()
                        ] or None
            except Exception:
                images_list = None
            done_seen = False
            async for evt in client.stream_chat(
                room=room,
                message=codex_prompt,
                thread_id=thread_id,
                workspace=workspace_path,
                sandbox_mode=codex_sandbox,
                approval_policy=codex_approval,
                model=codex_model,
                network_access_enabled=codex_network,
                profile=codex_profile,
                include_plan_tool=codex_include_plan_tool,
                full_auto=codex_full_auto,
                danger_bypass=codex_danger_bypass,
                config=codex_config,
                images=images_list,
                request_id=None,
            ):
                if cancel_ev.is_set():
                    break
                etype = evt.get("type")
                if etype == "token":
                    await _publish_event(
                        room, {"type": "token", "text": evt.get("text", "")}
                    )
                elif etype == "reasoning":
                    await _publish_event(
                        room,
                        {
                            "type": "reasoning",
                            "text": evt.get("text", ""),
                            "itemId": evt.get("itemId"),
                            "status": evt.get("status"),
                        },
                    )
                elif etype == "agent_message":
                    text = evt.get("text", "")
                    if text:
                        # Persist assistant reply so PM/DEV history renders
                        # if SSE drops.
                        add_message(room, "assistant", text)
                        await _publish_event(
                            room,
                            {
                                "type": "message",
                                "role": "assistant",
                                "text": text,
                                "itemId": evt.get("itemId"),
                                "status": evt.get("status"),
                            },
                        )
                    await _publish_event(
                        room,
                        {
                            "type": "agent_message",
                            "text": evt.get("text", ""),
                            "itemId": evt.get("itemId"),
                            "status": evt.get("status"),
                        },
                    )
                elif etype == "done":
                    done_seen = True
                    await _publish_event(room, {"type": "done"})
                    break
            if not done_seen:
                await _publish_event(room, {"type": "done"})
            _clear_active_stream(room)
            return

        async def _run_codex() -> None:
            nonlocal thread_id
            attempts, base_delay, max_delay = _codex_retry_config()
            delay = base_delay
            # Collect image attachments from the message context (UI/FILES)
            images_list: list[str] | None = None
            try:
                if context and isinstance(context, dict):
                    imgs = context.get("images")
                    if isinstance(imgs, list):
                        images_list = [
                            str(it.get("path")).strip()
                            for it in imgs
                            if isinstance(it, dict) and str(it.get("path")).strip()
                        ] or None
            except Exception:
                images_list = None
            cancel_ev = _cancel_event_for(room)

            if role == "pm-agent":
                patched_message = _apply_prompts(sys_prompt, user_prefix, codex_prompt)
            else:
                patched_message = codex_prompt

            attempt = 0
            request_id = None
            if request_key:
                request_id = str(uuid.uuid4())
                _set_setting(room, request_key, request_id)
                _track_active_stream(room, request_id=request_id, thread_id=thread_id)
            else:
                _track_active_stream(room, thread_id=thread_id)
            try:
                while attempt < attempts:
                    attempt += 1
                    cancel_ev.clear()
                    had_useful_event = False
                    retry_reason: str | None = None
                    try:
                        workspace_path = agent_path
                        if role == "pm-agent":
                            # Constrain PM commands to the DEV repo mount
                            pm_repo = _pm_repo_workspace_for_dev("dev")
                            if pm_repo:
                                workspace_path = str(pm_repo)
                        async for evt in client.stream_chat(
                            room=room,
                            message=patched_message,
                            thread_id=thread_id,
                            workspace=workspace_path,
                            sandbox_mode=codex_sandbox,
                            approval_policy=codex_approval,
                            model=codex_model,
                            network_access_enabled=codex_network,
                            profile=codex_profile,
                            include_plan_tool=codex_include_plan_tool,
                            full_auto=codex_full_auto,
                            danger_bypass=codex_danger_bypass,
                            config=codex_config,
                            images=images_list,
                            request_id=request_id,
                        ):
                            if cancel_ev.is_set():
                                break
                            etype = evt.get("type")
                            if etype == "thread":
                                had_useful_event = True
                                new_thread = evt.get("threadId")
                                if new_thread and new_thread != thread_id:
                                    thread_id = new_thread
                                    _set_setting(room, thread_key, new_thread)
                                    _track_active_stream(room, thread_id=new_thread)
                            elif etype == "token":
                                had_useful_event = True
                                await _publish_event(
                                    room, {"type": "token", "text": evt.get("text", "")}
                                )
                            elif etype == "reasoning":
                                had_useful_event = True
                                await _publish_event(
                                    room,
                                    {
                                        "type": "reasoning",
                                        "text": evt.get("text", ""),
                                        "itemId": evt.get("itemId"),
                                        "status": evt.get("status"),
                                    },
                                )
                            elif etype == "agent_message":
                                had_useful_event = True
                                await _publish_event(
                                    room,
                                    {
                                        "type": "agent_message",
                                        "text": evt.get("text", ""),
                                        "itemId": evt.get("itemId"),
                                        "status": evt.get("status"),
                                    },
                                )
                            elif etype == "command_execution":
                                had_useful_event = True
                                await _publish_event(
                                    room,
                                    {
                                        "type": "command_execution",
                                        "command": evt.get("command"),
                                        "output": evt.get("output"),
                                        "status": evt.get("status"),
                                        "itemId": evt.get("itemId"),
                                    },
                                )
                            elif etype == "log":
                                await _publish_event(
                                    room, {"type": "log", "text": evt.get("text", "")}
                                )
                            elif etype == "error":
                                err_text = str(evt.get("text") or "codex error")
                                if not had_useful_event and _is_retryable_codex_error(
                                    err_text
                                ):
                                    retry_reason = err_text
                                    break
                                await _publish_event(
                                    room,
                                    {"type": "error", "text": err_text},
                                )
                            elif etype == "usage":
                                usage = evt.get("usage")
                                had_useful_event = True
                                parts = []
                                if usage:
                                    inp = usage.get("input_tokens")
                                    cached = usage.get("cached_input_tokens")
                                    out = usage.get("output_tokens")
                                    if inp is not None:
                                        parts.append(f"input={inp}")
                                    if cached is not None:
                                        parts.append(f"cached={cached}")
                                    if out is not None:
                                        parts.append(f"output={out}")
                                text = "usage: " + (
                                    ", ".join(parts) if parts else "updated"
                                )
                                logger.info("%s %s", room, text)
                                await _publish_event(
                                    room, {"type": "log", "text": text}
                                )
                            elif etype == "plan":
                                had_useful_event = True
                                await _publish_event(
                                    room,
                                    {
                                        "type": "plan",
                                        "items": evt.get("items") or [],
                                        "phase": evt.get("phase"),
                                        "itemId": evt.get("itemId"),
                                    },
                                )
                            elif etype == "tool":
                                had_useful_event = True
                                await _publish_event(
                                    room,
                                    {
                                        "type": "tool",
                                        "name": evt.get("name"),
                                        "phase": evt.get("phase"),
                                        "text": evt.get("text"),
                                        "stdout": evt.get("stdout"),
                                        "stderr": evt.get("stderr"),
                                        "status": evt.get("status"),
                                        "itemId": evt.get("itemId"),
                                    },
                                )
                            elif etype == "done":
                                had_useful_event = True
                                await _publish_event(room, {"type": "done"})
                        if cancel_ev.is_set():
                            break
                        if (
                            retry_reason
                            and attempt < attempts
                            and not cancel_ev.is_set()
                        ):
                            await _publish_event(
                                room,
                                {
                                    "type": "log",
                                    "text": (
                                        "codex connection error; "
                                        f"retrying in {delay:.1f}s "
                                        f"({attempt}/{attempts})"
                                    ),
                                },
                            )
                            await asyncio.sleep(delay)
                            delay = min(delay * 2, max_delay)
                            continue
                        if retry_reason:
                            await _publish_event(
                                room,
                                {
                                    "type": "error",
                                    "text": retry_reason,
                                },
                            )
                        break
                    except (httpx.RequestError, httpx.HTTPStatusError) as exc:
                        err_text = _describe_httpx_error(exc)
                        if attempt >= attempts or cancel_ev.is_set():
                            await _publish_event(
                                room, {"type": "error", "text": err_text}
                            )
                            break
                        await _publish_event(
                            room,
                            {
                                "type": "log",
                                "text": (
                                    f"codex connection error; retrying in {delay:.1f}s "
                                    f"({attempt}/{attempts})"
                                ),
                            },
                        )
                        await asyncio.sleep(delay)
                        delay = min(delay * 2, max_delay)
                        continue
                    except Exception as e:  # pragma: no cover
                        await _publish_event(
                            room,
                            {"type": "error", "text": f"codex: {e}"},
                        )
                        break
                    else:
                        break
                    if cancel_ev.is_set():
                        break
            finally:
                if request_key:
                    _set_setting(room, request_key, "")
                _clear_active_stream(room)

        if use_codex_local:
            await _run_codex()
        else:
            asyncio.create_task(_run_codex())
    else:
        provider = get_provider_by_name(pname)

        async def _run_echo() -> None:
            try:
                async for tok in provider.stream(message):
                    await _publish_event(room, {"type": "token", "text": tok})
                await _publish_event(room, {"type": "done"})
            except Exception as e:  # pragma: no cover
                await _publish_event(room, {"type": "error", "text": f"provider: {e}"})

        asyncio.create_task(_run_echo())


async def _run_codex_auth_login(room: str) -> None:
    # serialize login attempts to avoid overlapping CLI prompts
    async with _CODEX_LOGIN_LOCK:
        bin_path = (os.getenv("CODEX_BIN") or "codex").strip() or "codex"
        raw_extra = (os.getenv("CODEX_AUTH_LOGIN_ARGS") or "").strip()
        extra_args: list[str] = []
        if raw_extra:
            try:
                extra_args = shlex.split(raw_extra)
            except ValueError as exc:
                await _publish_event(
                    room,
                    {
                        "type": "error",
                        "text": f"Invalid CODEX_AUTH_LOGIN_ARGS: {exc}",
                    },
                )
                await _publish_event(room, {"type": "done"})
                return

        cmd = [bin_path, "auth", "login", *extra_args]

        try:
            proc = await asyncio.create_subprocess_exec(*cmd, stdout=PIPE, stderr=PIPE)
        except FileNotFoundError:
            await _publish_event(
                room,
                {
                    "type": "error",
                    "text": f"codex binary not found: {bin_path}",
                },
            )
            await _publish_event(room, {"type": "done"})
            return
        except Exception as exc:  # pragma: no cover
            await _publish_event(
                room,
                {
                    "type": "error",
                    "text": f"codex auth login spawn error: {exc}",
                },
            )
            await _publish_event(room, {"type": "done"})
            return

        async def _relay(stream: asyncio.StreamReader | None, label: str) -> None:
            if not stream:
                return
            while True:
                line = await stream.readline()
                if not line:
                    break
                text = line.decode("utf-8", "replace").rstrip()
                if not text:
                    continue
                prefix = "" if label == "stdout" else "[stderr] "
                await _publish_event(
                    room,
                    {"type": "log", "text": f"codex auth: {prefix}{text}"},
                )

        stdout_task = asyncio.create_task(_relay(proc.stdout, "stdout"))
        stderr_task = asyncio.create_task(_relay(proc.stderr, "stderr"))
        code = await proc.wait()
        await asyncio.gather(stdout_task, stderr_task, return_exceptions=True)

        if code == 0:
            await _publish_event(
                room,
                {
                    "type": "log",
                    "text": (
                        "codex auth login completed. "
                        "Codex CLI should now be authenticated."
                    ),
                },
            )
            await _refresh_adapter_auth_cache()
        else:
            await _publish_event(
                room,
                {
                    "type": "error",
                    "text": f"codex auth login exited with code {code}.",
                },
            )
        await _publish_event(room, {"type": "done"})


async def _refresh_adapter_auth_cache() -> None:
    base = (os.getenv("CODEX_ADAPTER_URL") or "http://localhost:8787").rstrip("/")
    if not base:
        return
    url = f"{base}/codex/auth/refresh"
    try:
        async with httpx.AsyncClient(timeout=2) as ac:
            await ac.post(url)
    except Exception:
        return


routes = [
    Route("/health", health, methods=["GET"]),
    Route("/api/run_spec/preview", run_spec_preview, methods=["POST"]),
    Route("/chat/{room}", chat_send, methods=["POST"]),
    Route("/events/{room}", sse_events, methods=["GET"]),
    Route(
        "/api/task_registry/pm.assign_task",
        api_task_registry_assign,
        methods=["POST"],
    ),
    Route(
        "/api/task_registry/dev.task_update",
        api_task_registry_dev_update,
        methods=["POST"],
    ),
    Route(
        "/api/task_registry/pm.confirm_task",
        api_task_registry_confirm,
        methods=["POST"],
    ),
    Route(
        "/api/task_registry/task.get_state",
        api_task_registry_get_state,
        methods=["POST"],
    ),
    Route(
        "/api/task_registry/task.heartbeat",
        api_task_registry_heartbeat,
        methods=["POST"],
    ),
    Route(
        "/api/task_registry/pm.list_tasks_for_dev",
        api_task_registry_list_for_dev,
        methods=["POST"],
    ),
    Route(
        "/api/task_registry/stream",
        api_task_registry_stream,
        methods=["GET"],
    ),
    Route("/api/task_registry/tasks", api_task_registry_list, methods=["GET"]),
    Route(
        "/api/task_registry/mcp.health",
        api_task_registry_mcp_health,
        methods=["POST"],
    ),
    Route("/api/task_registry/copy_from_dev", api_copy_from_dev, methods=["POST"]),
    Route(
        "/api/task_registry/dev.publish_artifacts",
        api_dev_publish_artifacts,
        methods=["POST"],
    ),
]
middlewares = [
    Middleware(
        CORSMiddleware,
        allow_origins=os.getenv("CORS_ALLOW_ORIGINS", "*").split(","),
        allow_methods=["*"],
        allow_headers=["*"],
        allow_credentials=False,
    )
]


async def _pm_task_stream_watch():
    """
    Background listener for task registry events; nudges PM when tasks hit
    ready_for_review/done to reduce agent polling.
    """

    interesting = {TaskState.READY_FOR_REVIEW.value, TaskState.DONE.value}
    try:
        async for evt in broadcast.stream(TASK_STREAM_ROOM):
            if not isinstance(evt, dict):
                continue
            if evt.get("type") != "task_registry":
                continue
            task = evt.get("task") or {}
            state = str(task.get("state") or "").lower()
            task_id = task.get("task_id") or task.get("id")
            if state in interesting and task_id:
                await _publish_event(
                    "pm",
                    {
                        "type": "log",
                        "text": (
                            f"{task_id} is {state}; use task_wait_for_state to review."
                        ),
                    },
                )
    except asyncio.CancelledError:
        return


@asynccontextmanager
async def lifespan(app: Starlette):
    # Emit a one-line startup log indicating which DB we are using.
    try:
        from .db import DB_PATH as _DB_PATH

        await _publish_event(
            "pm",
            {
                "type": "log",
                "text": f"startup: using database at {_DB_PATH}",
            },
        )
    except Exception:
        pass

    # Align UI tasks with registry states at startup (best-effort).
    try:
        updated = reconcile_ui_tasks_with_registry()
        if updated:
            await _publish_event(
                "pm",
                {
                    "type": "log",
                    "text": f"startup: reconciled tasks {', '.join(map(str, updated))}",
                },
            )
    except Exception:
        pass

    watch_task = asyncio.create_task(_pm_watch_loop())
    task_stream_task = asyncio.create_task(_pm_task_stream_watch())
    try:
        yield
    finally:
        watch_task.cancel()
        task_stream_task.cancel()
        with suppress(asyncio.CancelledError):
            await watch_task
            await task_stream_task
        await shutdown_codex_mcp_server()


app = Starlette(
    debug=os.getenv("DEBUG", "0") == "1",
    routes=routes,
    middleware=middlewares,
    lifespan=lifespan,
)
if Path("web/static").exists():
    app.mount("/static", StaticFiles(directory="web/static"), name="static")
if Path("style/necronomicon_brand_pack").exists():
    app.mount(
        "/brand",
        StaticFiles(directory="style/necronomicon_brand_pack"),
        name="brand",
    )
if Path("style").exists():
    app.mount("/style", StaticFiles(directory="style"), name="style")

TEMPLATES = Jinja2Templates(directory="web/templates")
TEMPLATES.env.globals["slash_commands"] = SLASH_COMMANDS


def _filter_time_hm(value: str) -> str:
    try:
        dt = datetime.fromisoformat(value)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt.astimezone(UTC).strftime("%H:%M")
    except Exception:
        return value


TEMPLATES.env.filters["time_hm"] = _filter_time_hm
TEMPLATES.env.filters["repo_path"] = display_repo_path


async def _pm_watch_loop():
    # Background watcher: on dev 'done', complete current task and dispatch next
    while True:
        from .db import get_setting as _get
        from .db import set_task_status as _set_status

        async for evt in broadcast.stream("dev"):
            pm_schema = _get("pm", "pm_run_schema") or "legacy"
            if pm_schema == SCHEMA_MULTI:
                # Multi-agent runs rely on per-task mirrors and callbacks
                continue
            # Guard: keep pm_active flags consistent with registry state.
            try:
                updated = reconcile_active_task_flags()
                if updated:
                    await _publish_event(
                        "pm",
                        {
                            "type": "log",
                            "text": (
                                "reconcile: aligned tasks "
                                + ", ".join(map(str, updated))
                            ),
                        },
                    )
                    # If a PM-owned task was requeued (retry), dispatch it now so
                    # integration checks resume without waiting for manual nudges.
                    try:
                        from .db import get_setting as _get_setting
                        from .db import list_tasks as _list_tasks

                        tasks = _list_tasks("pm")
                        needs_dispatch = [
                            t
                            for t in tasks
                            if t["status"] == "retry"
                            and (t.get("target_room") or "dev") == "pm"
                        ]
                        if needs_dispatch and (
                            (_get_setting("pm", "pm_active") or "0") != "1"
                        ):
                            await pm_next_and_dispatch(
                                _enqueue_message, "pm", on_dispatch=_on_task_dispatch
                            )
                    except Exception:
                        pass
                try:
                    await _maybe_nag_stale_dev_tasks()
                except Exception:
                    pass
            except Exception:
                pass
            # auto-retry on error
            if evt.get("type") == "error" and (_get("pm", "pm_active") == "1"):
                from .db import inc_task_retry as _inc_retry
                from .db import last_message as _last_msg

                # retry limit (db setting overrides env)
                try:
                    max_retry = int(
                        _get("pm", "pm_max_retry") or os.getenv("PM_MAX_RETRY", "2")
                    )
                except Exception:
                    max_retry = 2
                last = _last_msg("dev")
                task_id = None
                if last:
                    import re

                    m = re.search(
                        r"\[task:(\d+)\]", last["message"]
                    )  # type: ignore[index]
                    if m:
                        task_id = int(m.group(1))
                if not task_id:
                    hint = _get("pm", "pm_active_task")
                    if hint:
                        try:
                            task_id = int(hint)
                        except Exception:
                            task_id = None
                if task_id:
                    err_text = _event_payload_to_text(evt) or "codex run failed"
                    _registry_record_update(
                        task_id,
                        status="blocked",
                        summary="Command run failed; retrying",
                        details=err_text,
                        actor_room="pm",
                        actor_kind="pm",
                    )
                    count = _inc_retry(task_id)
                    if count <= max_retry:
                        msg = (
                            f"orchestrator: retry task {task_id} "
                            f"({count}/{max_retry})"
                        )
                        await _publish_event("pm", {"type": "log", "text": msg})
                        from .pm_orchestrator import (
                            dispatch_task_by_id as _dispatch_task,
                        )

                        await _dispatch_task(_enqueue_message, "pm", task_id)
                        continue
                    else:
                        from .db import set_task_status as _set_task_status

                        _set_task_status(task_id, "failed", err="auto-retries exceeded")
                        _registry_record_update(
                            task_id,
                            status="failed",
                            summary="Retries exhausted",
                            details=err_text,
                            actor_room="pm",
                            actor_kind="pm",
                        )
                        msg2 = (
                            f"orchestrator: task {task_id} failed after {count} "
                            "retries"
                        )
                        await _publish_event("pm", {"type": "log", "text": msg2})
                        # webhook for failure
                        try:
                            from .pm_orchestrator import _webhook_notify as _wh

                            await _wh({"type": "task_failed", "task_id": task_id})
                        except Exception:
                            pass
                nxt = await pm_next_and_dispatch(
                    _enqueue_message, "pm", on_dispatch=_on_task_dispatch
                )
                if nxt is None:
                    await pm_final_summary(_enqueue_message, "pm")
                continue

            if evt.get("type") == "done" and (_get("pm", "pm_active") == "1"):
                # mark first in_progress as done and dispatch next
                from .db import _get_conn
                from .db import last_message as _last_msg
                from .db import set_task_output as _set_out

                cx = _get_conn()
                cur = cx.execute(
                    (
                        "SELECT id FROM tasks WHERE room=? AND status='in_progress' "
                        "ORDER BY seq ASC LIMIT 1"
                    ),
                    ("pm",),
                )
                # Prefer explicit id from last Dev message token [task:N]
                last = _last_msg("dev")
                token_id = None
                if last:
                    import re

                    m = re.search(
                        r"\[task:(\d+)\].*?(done|completed|ok)\b",
                        last["message"],  # type: ignore[index]
                        re.I,
                    )
                    if m:
                        token_id = int(m.group(1))
                # Or use active task id hint
                active_id = token_id or _get("pm", "pm_active_task")
                row = cur.fetchone()
                if not active_id and not token_id:
                    # Optional auto-review: try to infer completion heuristically
                    auto = os.getenv("PM_AUTO_REVIEW", "0").strip().lower() in {
                        "1",
                        "true",
                        "on",
                        "yes",
                    }
                    if auto and last and last.get("message"):
                        _msg = str(last["message"])  # type: ignore[index]

                        def _looks_complete(text: str) -> bool:
                            t = text.lower()
                            success_terms = [
                                "implemented",
                                "added",
                                "updated",
                                "refactored",
                                "tests pass",
                                "all tests passed",
                                "patch attached",
                                "applied patch",
                                "ready for review",
                                "done",
                            ]
                            return any(term in t for term in success_terms)

                        if _looks_complete(_msg):
                            # If we have an in-progress row, mark it done; else just log
                            if row:
                                _set_status(row[0], "done")
                                _set_out(row[0], _msg)
                                _registry_handle_legacy_done(row[0], _msg)
                            await _publish_event(
                                "pm",
                                {
                                    "type": "log",
                                    "text": "orchestrator: auto-marked done",
                                },
                            )
                            nxt = await pm_next_and_dispatch(
                                _enqueue_message, "pm", on_dispatch=_on_task_dispatch
                            )
                            if nxt is None:
                                await pm_final_summary(_enqueue_message, "pm")
                            continue
                        else:
                            # Ask DEV to continue and include the explicit done token
                            hint = _get("pm", "pm_active_task")
                            target = f"[task:{hint}] " if hint else ""
                            task_ref = f"task:{hint}" if hint else "the active task"
                            await _enqueue_message(
                                "dev",
                                (
                                    f"{target}Continue until the task is complete. "
                                    "When you're ready for review, call the "
                                    "dev_task_update tool (POST "
                                    "/api/task_registry/dev.task_update) "
                                    f"with task_id '{task_ref}' and status "
                                    "'ready_for_review'."
                                ),
                                role="pm-agent",
                            )
                            # Do not advance yet
                            continue
                    # Stricter ack: ignore ambiguous done
                    await _publish_event(
                        "pm",
                        {
                            "type": "log",
                            "text": "orchestrator: ignored done (no [task:N] ack)",
                        },
                    )
                    continue
                if active_id:
                    try:
                        target_id = int(active_id)
                        _set_status(target_id, "done")
                        if last:
                            _set_out(target_id, last["message"])  # type: ignore[index]
                    except Exception:
                        target_id = None
                        if row:
                            _set_status(row[0], "done")
                            if last:
                                _set_out(row[0], last["message"])  # type: ignore[index]
                            target_id = row[0]
                    else:
                        if last:
                            target_id = target_id
                        else:
                            target_id = int(active_id)
                elif row:
                    _set_status(row[0], "done")
                    if last:
                        _set_out(row[0], last["message"])  # type: ignore[index]
                    target_id = row[0]
                else:
                    target_id = None
                if target_id is not None:
                    _registry_handle_legacy_done(
                        target_id, last.get("message") if last else None
                    )
                nxt = await pm_next_and_dispatch(
                    _enqueue_message, "pm", on_dispatch=_on_task_dispatch
                )
                if nxt is None:
                    await pm_final_summary(_enqueue_message, "pm")


async def ui_index(request: Request) -> HTMLResponse:
    from .db import get_agent as _get_agent
    from .db import list_agents as _list_agents

    agents = [row["room"] for row in _list_agents()]
    rooms: list[str] = []
    if "pm" in agents:
        rooms.append("pm")
    elif agents:
        rooms.append(agents[0])
    else:
        rooms.append("pm")
    history = {
        room: {"timeline": _prepare_timeline(recent_timeline(room, limit=100))}
        for room in rooms
    }
    counts = {room: timeline_count(room) for room in rooms}
    # current provider per room
    from .db import get_setting as _get_setting

    providers = {
        room: _normalize_provider(_get_setting(room, "provider")) for room in rooms
    }
    # metadata for pane headers
    labels: dict[str, str | None] = {}
    kinds: dict[str, str] = {}
    paths: dict[str, str | None] = {}
    for r in rooms:
        a = _get_agent(r)
        if a:
            if hasattr(a, "_mapping"):
                data = a._mapping
            elif isinstance(a, Mapping):
                data = a
            else:
                data = {
                    "room": a[0] if len(a) > 0 else None,
                    "kind": a[1] if len(a) > 1 else None,
                    "label": a[2] if len(a) > 2 else None,
                    "path": a[3] if len(a) > 3 else None,
                }
            labels[r] = data.get("label")
            kind = data.get("kind") or ("pm" if r.startswith("pm") else "dev")
            kinds[r] = kind
            raw_path = data.get("path")
        else:
            kind = "pm" if r.startswith("pm") else "dev"
            labels[r] = None
            kinds[r] = kind
            raw_path = None
        if not raw_path and kind == "dev":
            raw_path = "."
        paths[r] = raw_path
    # adapter status (fast, best-effort). Prefer API base, but allow local
    # fallback even when CODEX_ADAPTER_URL is set so the badge stays green when
    # codex-local is healthy.
    adapter_status = {"up": False, "version": None}
    try:
        import httpx  # type: ignore

        api_base = os.getenv("CODEX_ADAPTER_URL", "http://localhost:8787").rstrip("/")
        local_base = os.getenv("CODEX_LOCAL_URL", "http://localhost:8790").rstrip("/")
        bases = [api_base]
        if local_base not in bases:
            bases.append(local_base)
        with httpx.Client(timeout=0.3) as c:
            for base in bases:
                try:
                    r = c.get(f"{base}/codex/version")
                except Exception:
                    try:
                        r = c.get(f"{base}/health")
                    except Exception:
                        continue
                if r.status_code == 200:
                    adapter_status["up"] = True
                    adapter_status["version"] = r.json().get("version") or base
                    break
    except Exception:
        adapter_status = {"up": False, "version": None}
    return TEMPLATES.TemplateResponse(
        request,
        "index.html",
        {
            "rooms": rooms,
            "agents": agents,
            "history": history,
            "counts": counts,
            "real_apply_enabled": os.getenv("APPLY_REAL", "0") == "1",
            "providers": providers,
            "adapter_status": adapter_status,
            "labels": labels,
            "kinds": kinds,
            "paths": paths,
            "file_roots": get_repo_choices(),
        },
    )


async def ui_send(request: Request) -> HTMLResponse:
    room = request.path_params.get("room", "default")
    form = await request.form()
    message = str(form.get("message", "")).strip()
    context_raw = form.get("context_payload")
    context_obj = None
    if context_raw:
        try:
            context_obj = json.loads(str(context_raw))
        except Exception:
            context_obj = None
    merged, context_meta = _merge_message_with_context(message, context_obj)
    if not merged:
        return HTMLResponse("", status_code=204)
    # Persist immediately so the UI can render the bubble and clear the input
    _persist_message(room, merged, role="you", context=context_meta)
    # Kick off agent handling asynchronously to avoid blocking the HTMX response
    asyncio.create_task(
        _enqueue_message(
            room,
            merged,
            role="you",
            context=context_meta,
            already_persisted=True,
        )
    )
    return TEMPLATES.TemplateResponse(
        request,
        "_message.html",
        {
            "room": room,
            "role": "you",
            "text": message,
            "context": context_meta,
        },
    )


app.add_route("/", ui_index, methods=["GET"])
app.add_route("/ui/send/{room}", ui_send, methods=["POST"])


def _pane_context(room: str) -> dict[str, Any]:
    from .db import get_agent as _get_agent
    from .db import get_setting as _get_setting

    provider = _normalize_provider(_get_setting(room, "provider"))
    history = {"timeline": _prepare_timeline(recent_timeline(room, limit=100))}
    count = timeline_count(room)
    agent = _get_agent(room)
    label = agent["label"] if agent else None
    agent_kind = agent["kind"] if agent else ("pm" if room.startswith("pm") else "dev")
    agent_path = agent["path"] if agent else None
    if (not agent_path) and agent_kind == "dev":
        agent_path = "."
    return {
        "room": room,
        "provider": provider,
        "history": history,
        "count": count,
        "label": label,
        "agent_kind": agent_kind,
        "agent_path": agent_path,
    }


def _render_pane(request: Request, room: str) -> HTMLResponse:
    context = _pane_context(room)
    return TEMPLATES.TemplateResponse(request, "partials/_pane.html", context)


async def ui_pane(request: Request) -> HTMLResponse:
    room = request.path_params.get("room", "pm")
    return _render_pane(request, room)


async def ui_stop(request: Request) -> HTMLResponse:
    room = request.path_params.get("room", "pm")
    await _cancel_stream_for_room(room)
    await _publish_event(room, {"type": "log", "text": "stop requested"})
    await _publish_event(room, {"type": "done"})
    return HTMLResponse("", status_code=204)


app.add_route("/ui/pane/{room}", ui_pane, methods=["GET"])


async def ui_tree(request: Request) -> HTMLResponse:
    rel = request.query_params.get("rel", ".")
    show_hidden = (request.query_params.get("show_hidden") or "").lower() in {
        "1",
        "true",
        "on",
        "yes",
    }
    items = list_tree(rel, show_hidden=show_hidden)
    return TEMPLATES.TemplateResponse(
        request, "_file_tree.html", {"items": items, "show_hidden": show_hidden}
    )


async def ui_snippet(request: Request) -> JSONResponse:
    rel = request.query_params.get("path")
    if not rel:
        return JSONResponse({"error": "path required"}, status_code=400)
    try:
        snippet, truncated = read_snippet(rel)
        path = safe_path(rel)
        file_size = path.stat().st_size
    except Exception as e:  # pragma: no cover
        return JSONResponse({"error": str(e)}, status_code=404)
    display = display_repo_path(path)
    payload = {
        "path": rel,
        "display": display,
        "content": snippet,
        "bytes": len(snippet.encode("utf-8")),
        "file_bytes": file_size,
        "truncated": truncated,
    }
    return JSONResponse(payload)


async def ui_files_index(request: Request) -> JSONResponse:
    base = request.query_params.get("base") or "."
    room = (request.query_params.get("room") or "pm").strip() or "pm"
    try:
        resolved = safe_path(base)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    files, total, truncated = get_repo_index(resolved)
    choice = get_repo_choice_for_value(resolved)
    label = choice.label if choice else (resolved.name or str(resolved))
    alias_source = label or resolved.name or "repo"
    alias = slugify_workspace_name(alias_source)
    mount_path, mount_error = _ensure_pm_repo_link(room, resolved, alias)
    payload = {
        "base": str(resolved),
        "room": room,
        "label": label,
        "alias": alias,
        "files": files,
        "total": total,
        "truncated": truncated,
        "mount_path": str(mount_path) if mount_path else None,
    }
    if mount_error:
        payload["mount_error"] = mount_error
    return JSONResponse(payload)


app.add_route("/ui/tree", ui_tree, methods=["GET"])
app.add_route("/ui/snippet", ui_snippet, methods=["GET"])
app.add_route("/ui/files/index", ui_files_index, methods=["GET"])


async def ui_repo_choices(request: Request) -> JSONResponse:
    """Return available repo choices for the Files dropdown.

    Accepts optional `force=1` to bypass the cached list so the UI can
    immediately reflect newly created projects.
    """
    force = (request.query_params.get("force") or "0").lower() in {
        "1",
        "true",
        "yes",
        "on",
    }
    if force:
        # Nudge the fs repo cache to refresh on next read
        try:
            from . import fs as _fs  # type: ignore

            _fs._repo_cache["ts"] = 0.0  # type: ignore[attr-defined]
        except Exception:
            pass
    return JSONResponse({"choices": get_repo_choices()})


app.add_route("/ui/repos/choices", ui_repo_choices, methods=["GET"])


async def ui_pm_workspace_index(request: Request) -> JSONResponse:
    """List files under the PM workspace root for mention hints.

    This complements the repo-based index used by the Files selector so that
    PM can also reference top-level workspace files like AGENTS.md.
    """
    room = (request.query_params.get("room") or "pm").strip() or "pm"
    ws = _pm_workspace_for_room(room)
    if not ws:
        from .db import get_agent as _get_agent

        agent = _get_agent(room)
        label = agent["label"] if agent else None
        try:
            new_ws = ensure_pm_workspace(room, label)
            update_agent_path(room, new_ws)
            ws = Path(new_ws)
        except Exception:
            return JSONResponse({"error": "pm workspace unavailable"}, status_code=404)
    files, total, truncated = get_repo_index(ws)
    payload = {
        "base": str(ws),
        "room": room,
        "label": "PM Workspace",
        "alias": "pm",
        "files": files,
        "total": total,
        "truncated": truncated,
    }
    return JSONResponse(payload)


app.add_route("/ui/files/pm_workspace_index", ui_pm_workspace_index, methods=["GET"])


async def preview_stream(request: Request) -> StreamingResponse:
    rel = request.query_params.get("path")
    if not rel:
        return JSONResponse({"error": "path required"}, status_code=400)

    async def event_gen() -> AsyncIterator[bytes]:
        try:
            path = safe_path(rel)
            if not path.exists():
                raise FileNotFoundError(rel)
            if path.is_dir():
                raise IsADirectoryError(rel)

            stat = path.stat()
            mime, _ = mimetypes.guess_type(path.name)
            mime = mime or "text/plain"
            is_image = mime.startswith("image/")

            if is_image:
                raw, truncated = await asyncio.to_thread(
                    _read_limited_bytes, path, PREVIEW_IMAGE_MAX_BYTES
                )
                payload = {
                    "type": "preview-meta",
                    "path": rel,
                    "mode": "image",
                    "mime": mime,
                    "size": stat.st_size,
                    "truncated": truncated,
                    "limit": PREVIEW_IMAGE_MAX_BYTES,
                }
                yield _sse_data(payload).encode()
                encoded = base64.b64encode(raw).decode("ascii")
                yield _sse_data(
                    {"type": "preview-image", "data": encoded, "mime": mime}
                ).encode()
            else:
                raw, truncated = await asyncio.to_thread(
                    _read_limited_bytes, path, PREVIEW_TEXT_MAX_BYTES
                )
                if b"\x00" in raw:
                    raise ValueError("Preview supports only text/code or images")
                text = raw.decode("utf-8", errors="replace")
                payload = {
                    "type": "preview-meta",
                    "path": rel,
                    "mode": "text",
                    "mime": mime if mime.startswith("text/") else "text/plain",
                    "size": stat.st_size,
                    "truncated": truncated,
                    "limit": PREVIEW_TEXT_MAX_BYTES,
                }
                yield _sse_data(payload).encode()
                for chunk in _chunk_text(text):
                    yield _sse_data({"type": "preview-chunk", "chunk": chunk}).encode()
        except Exception as exc:
            yield _sse_data({"type": "preview-error", "message": str(exc)}).encode()
        finally:
            yield _sse_data({"type": "preview-complete"}).encode()

    return StreamingResponse(
        event_gen(), media_type="text/event-stream", headers=SSE_HEADERS
    )


app.add_route("/preview", preview_stream, methods=["GET"])


async def ui_upload(request: Request) -> HTMLResponse:
    room = request.path_params.get("room", "pm")
    form = await request.form()
    file = form.get("file")
    selected_path = (form.get("path") or "").strip()
    preview_only = (request.query_params.get("preview") or "0").lower() in {
        "1",
        "true",
        "yes",
        "on",
    }
    text = ""
    if file:
        data = await file.read()  # type: ignore[attr-defined]
        text = data.decode("utf-8", errors="ignore")
        name = getattr(file, "filename", "spec.md")  # type: ignore[attr-defined]
    elif selected_path:
        try:
            safe = safe_path(selected_path)
            text = safe.read_text(encoding="utf-8")
            name = Path(selected_path).name or "spec.md"
        except Exception:
            return HTMLResponse("Invalid spec path", status_code=400)
    else:
        return HTMLResponse("", status_code=400)
    # save copy to uploads for traceability
    updir = Path("uploads")
    updir.mkdir(exist_ok=True)
    path = updir / name
    path.write_text(text, encoding="utf-8")
    # kick off extraction and first dispatch
    from .pm_orchestrator import start_from_markdown as _start
    from .run_spec_parser import RunSpecError

    if preview_only:
        from .db import clear_tasks as _clear_tasks

        _clear_tasks(room)

    created_agents: list[dict[str, str]] = []
    try:
        created_agents = await _start(room, str(path), text, activate=not preview_only)
    except RunSpecError as exc:
        await _publish_event(room, {"type": "error", "text": str(exc)})
        return HTMLResponse(str(exc), status_code=400)
    triggers: dict[str, object] = {}
    if created_agents:
        triggers["agents-refresh"] = {"source": "run_spec", "created": created_agents}
    if preview_only:
        await _publish_event(
            room,
            {
                "type": "log",
                "text": f"orchestrator: loaded {name} for review",
            },
        )
        resp = await ui_tasks(request)
        triggers["run-spec-previewed"] = {"room": room}
        if triggers:
            resp.headers["HX-Trigger"] = json.dumps(triggers)
        return resp
    # dispatch first task automatically
    await pm_dispatch_ready(_enqueue_message, room, on_dispatch=_on_task_dispatch)
    await _publish_event(
        room, {"type": "log", "text": f"orchestrator: started from {name}"}
    )
    resp = await ui_tasks(request)
    triggers["run-spec-started"] = {"room": room}
    if triggers:
        resp.headers["HX-Trigger"] = json.dumps(triggers)
    return resp


async def ui_run_spec_start(request: Request) -> HTMLResponse:
    room = request.path_params.get("room", "pm")
    from .db import pending_count as _pending
    from .db import set_setting as _set_setting

    if _pending(room) <= 0:
        return HTMLResponse(
            "No pending tasks. Upload a Run Spec first.", status_code=400
        )
    _set_setting("pm", "pm_block_agent", "0")
    await pm_dispatch_ready(_enqueue_message, room, on_dispatch=_on_task_dispatch)
    await _publish_event(
        room,
        {"type": "log", "text": "orchestrator: manually started Run Spec"},
    )
    resp = await ui_tasks(request)
    resp.headers["HX-Trigger"] = json.dumps({"run-spec-started": {"room": room}})
    return resp


async def ui_tasks(request: Request) -> HTMLResponse:
    room = request.path_params.get("room", "pm")
    from .db import list_tasks as _list

    filt = (request.query_params.get("filter") or "all").lower()
    tasks = _list(room)
    if filt == "pending":
        tasks = [t for t in tasks if t["status"] in ("todo", "retry", "in_progress")]
    elif filt == "failed":
        tasks = [t for t in tasks if t["status"] == "failed"]
    # progress
    total = len(tasks)
    done = len([t for t in tasks if t["status"] == "done"])
    return TEMPLATES.TemplateResponse(
        request,
        "tasks.html",
        {"tasks": tasks, "room": room, "total": total, "done": done},
    )


async def ui_task_dispatch_one(request: Request) -> HTMLResponse:
    room = request.path_params.get("room", "pm")
    form = await request.form()
    try:
        task_id = int(form.get("task_id", "0"))
    except Exception:
        task_id = 0
    if task_id <= 0:
        return HTMLResponse("", status_code=400)
    from .pm_orchestrator import dispatch_task_by_id as _dispatch_task

    await _dispatch_task(_enqueue_message, room, task_id, on_dispatch=_on_task_dispatch)
    return await ui_tasks(request)


async def ui_prompts_get(request: Request) -> HTMLResponse:
    room = request.path_params.get("room", "pm")
    settings = get_settings(room)
    sys_prompt = settings.get("system_prompt") or (
        PM_SYSTEM_PROMPT if _agent_kind(room) == "pm" else DEV_SYSTEM_PROMPT
    )
    user_pref = settings.get("user_prompt_prefix") or (
        PM_USER_PREFIX if _agent_kind(room) == "pm" else DEV_USER_PREFIX
    )
    return TEMPLATES.TemplateResponse(
        request,
        "_prompts.html",
        {"room": room, "system": sys_prompt, "user_prefix": user_pref},
    )


async def ui_prompts_save(request: Request) -> HTMLResponse:
    room = request.path_params.get("room", "pm")
    form = await request.form()
    sys_prompt = str(form.get("system_prompt", "")).strip()
    user_pref = str(form.get("user_prompt_prefix", "")).strip()
    from .db import set_setting as _set_setting

    if sys_prompt:
        _set_setting(room, "system_prompt", sys_prompt)
    else:
        _set_setting(room, "system_prompt", "")
    if user_pref:
        _set_setting(room, "user_prompt_prefix", user_pref)
    else:
        _set_setting(room, "user_prompt_prefix", "")
    await _publish_event(room, {"type": "log", "text": "prompts updated"})
    return await ui_prompts_get(request)


# Custom security middlewares loaded after routes to keep things simple
from .security import (  # noqa: E402
    BasicAuthMiddleware,
    RateLimitMiddleware,
)

app.add_middleware(BasicAuthMiddleware)
app.add_middleware(RateLimitMiddleware)


async def ui_history_messages(request: Request) -> HTMLResponse:
    room = request.path_params.get("room", "default")
    # Clamp PM timeline pulls to the room workspace so other repos stay hidden.
    try:
        skip = int(request.query_params.get("skip", "0"))
    except ValueError:
        skip = 0
    chunk = _prepare_timeline(timeline_chunk(room, skip=skip, limit=20))
    total = timeline_count(room)
    remaining = max(total - (skip + len(chunk)), 0)
    context = {"timeline": chunk, "room": room, "skip": skip, "remaining": remaining}
    return TEMPLATES.TemplateResponse(request, "_timeline.html", context)


async def ui_clear(request: Request) -> HTMLResponse:
    room = request.path_params.get("room", "default")
    clear_history(room)
    return HTMLResponse("")


app.add_route("/ui/history/{room}/messages", ui_history_messages, methods=["GET"])
app.add_route("/ui/clear/{room}", ui_clear, methods=["POST"])


async def ui_apply(request: Request) -> HTMLResponse:
    room = request.path_params.get("room", "default")
    form = await request.form()
    patch = str(form.get("patch", ""))
    # Safety: limit size
    if not patch or len(patch) > 50000:
        return HTMLResponse("", status_code=400)
    # Real apply forward if enabled
    if os.getenv("APPLY_REAL", "0") == "1":
        await _publish_event(
            room,
            {
                "type": "error",
                "text": (
                    "Real apply is unavailable in the SDK adapter. " "Set APPLY_REAL=0."
                ),
            },
        )
        await _publish_event(room, {"type": "done"})
        return HTMLResponse("", status_code=409)
    await _publish_event(room, {"type": "patch", "text": patch})
    added = sum(
        1
        for line in patch.splitlines()
        if line.startswith("+") and not line.startswith("+++")
    )
    deleted = sum(
        1
        for line in patch.splitlines()
        if line.startswith("-") and not line.startswith("---")
    )
    files = sum(
        1
        for line in patch.splitlines()
        if line.startswith("*** ")
        and ("Add File:" in line or "Update File:" in line or "Delete File:" in line)
    )
    await _publish_event(
        room,
        {
            "type": "log",
            "text": f"simulate apply (UI): {files} files, +{added}/-{deleted} lines",
        },
    )
    await _publish_event(room, {"type": "done"})
    return HTMLResponse("", status_code=204)


app.add_route("/ui/apply/{room}", ui_apply, methods=["POST"])


async def ui_codex_auth_login(request: Request) -> JSONResponse:
    form = await request.form()
    raw_room = str(form.get("room", "pm"))
    room = raw_room.strip() or "pm"
    if _CODEX_LOGIN_LOCK.locked():
        await _publish_event(
            room,
            {
                "type": "log",
                "text": (
                    "codex auth login already running elsewhere; "
                    "wait for it to finish."
                ),
            },
        )
        return JSONResponse({"error": "already running"}, status_code=409)
    await _publish_event(
        room,
        {
            "type": "log",
            "text": (
                "codex auth login requested. "
                "Follow the prompts below to complete the browser flow."
            ),
        },
    )
    asyncio.create_task(_run_codex_auth_login(room))
    return JSONResponse({"started": True, "room": room})


app.add_route("/ui/codex/auth/login", ui_codex_auth_login, methods=["POST"])


async def ui_set_provider(request: Request) -> HTMLResponse:
    room = request.path_params.get("room", "default")
    form = await request.form()
    provider_raw = str(form.get("provider", "codex-local")).lower()
    if provider_raw not in {"echo", "openai", "codex-api", "codex-local", "codex"}:
        return HTMLResponse("", status_code=400)
    from .db import set_setting as _set_setting

    _set_setting(room, "provider", _normalize_provider(provider_raw))
    # Reset dangerous bypass when switching providers
    _set_setting(room, "codex_danger_bypass", "0")
    return _render_pane(request, room)


app.add_route("/ui/provider/{room}", ui_set_provider, methods=["POST"])
app.add_route("/ui/upload/{room}", ui_upload, methods=["POST"])
app.add_route("/ui/run_spec/start/{room}", ui_run_spec_start, methods=["POST"])
app.add_route("/ui/tasks/{room}", ui_tasks, methods=["GET"])


app.add_route("/ui/task_registry", ui_task_registry_panel, methods=["GET"])
app.add_route("/ui/task/dispatch_one/{room}", ui_task_dispatch_one, methods=["POST"])
app.add_route("/ui/prompts/{room}", ui_prompts_get, methods=["GET"])
app.add_route("/ui/prompts/{room}", ui_prompts_save, methods=["POST"])
app.add_route("/ui/stop/{room}", ui_stop, methods=["POST"])


async def ui_task_status(request: Request) -> HTMLResponse:
    form = await request.form()
    task_id = int(form.get("task_id", "0"))
    action = str(form.get("action", "")).lower()
    from .db import set_task_status as _set_status

    if task_id <= 0 or action not in {"done", "retry", "in_progress", "todo"}:
        return HTMLResponse("", status_code=400)
    _set_status(task_id, action)
    if action == "done":
        _registry_confirm_task(
            task_id,
            decision="accepted",
            notes="Marked done via UI",
        )
    elif action in {"retry", "in_progress"}:
        _registry_record_update(
            task_id,
            status="in_progress",
            summary="Reopened via UI",
            actor_room="pm",
            actor_kind="pm",
        )
    elif action == "todo":
        _registry_record_update(
            task_id,
            status="pending",
            summary="Reset to todo via UI",
            actor_room="pm",
            actor_kind="pm",
        )
    return HTMLResponse("", status_code=204)


async def ui_task_dispatch(request: Request) -> HTMLResponse:
    # manually dispatch next task
    await pm_dispatch_ready(_enqueue_message, "pm", on_dispatch=_on_task_dispatch)
    await _publish_event("pm", {"type": "log", "text": "orchestrator: manual dispatch"})
    return HTMLResponse("", status_code=204)


async def ui_task_cancel_all(request: Request) -> HTMLResponse:
    from .db import list_tasks as _list
    from .db import set_setting as _set_setting
    from .db import set_task_status as _set_status

    tasks = [dict(t) for t in _list("pm")]
    # Cancel streams for all rooms involved in this run (including pm), not just
    # the ones currently marked in_progress. This avoids dangling dev/pm turns
    # that keep codex-local threads alive after UI "Cancel all".
    involved_rooms = {
        (t.get("target_room") or "dev") for t in tasks if t.get("target_room")
    }
    involved_rooms.add("pm")
    ordered_rooms = sorted(involved_rooms)
    await asyncio.gather(*(_cancel_stream_for_room(r) for r in ordered_rooms))
    for t in tasks:
        if t["status"] != "done":
            _set_status(t["id"], "failed")
            _registry_record_update(
                t["id"],
                status="failed",
                summary="Cancelled via UI",
                actor_room="pm",
                actor_kind="pm",
            )
    _set_setting("pm", "pm_active", "0")
    _set_setting("pm", "pm_block_agent", "1")
    _set_setting("pm", "pm_active_task", "")
    await _publish_event(
        "pm", {"type": "log", "text": "orchestrator: cancelled all tasks"}
    )
    cancel_text = "orchestrator: cancel requested"
    pm_stop_text = "stop requested (cancel all)"
    for room in ordered_rooms:
        if room != "pm":
            await _publish_event(room, {"type": "log", "text": cancel_text})
            await _publish_event(room, {"type": "done"})
        else:
            await _publish_event("pm", {"type": "log", "text": pm_stop_text})
            await _publish_event("pm", {"type": "done"})
    return HTMLResponse("", status_code=204)


async def ui_task_resume(request: Request) -> HTMLResponse:
    from .db import list_tasks as _list
    from .db import set_setting as _set_setting
    from .db import set_task_status as _set_status

    tasks = _list("pm")
    for t in tasks:
        if t["status"] in {"failed", "in_progress"}:
            _set_status(t["id"], "retry")
            _registry_record_update(
                t["id"],
                status="in_progress",
                summary="Resumed via UI",
                actor_room="pm",
                actor_kind="pm",
            )
    _set_setting("pm", "pm_active", "1")
    _set_setting("pm", "pm_block_agent", "0")
    _set_setting("pm", "pm_active_task", "")
    await pm_dispatch_ready(_enqueue_message, "pm", on_dispatch=_on_task_dispatch)
    await _publish_event("pm", {"type": "log", "text": "orchestrator: resumed"})
    return HTMLResponse("", status_code=204)


app.add_route("/ui/task/status", ui_task_status, methods=["POST"])
app.add_route("/ui/task/cancel_all", ui_task_cancel_all, methods=["POST"])
app.add_route("/ui/task/resume", ui_task_resume, methods=["POST"])
app.add_route("/ui/task/dispatch", ui_task_dispatch, methods=["POST"])


async def ui_tasks_export(request: Request) -> HTMLResponse:
    room = request.path_params.get("room", "pm")
    filt = (request.query_params.get("filter") or "all").lower()
    from .db import list_tasks as _list

    tasks = _list(room)
    if filt == "pending":
        tasks = [t for t in tasks if t["status"] in ("todo", "retry", "in_progress")]
    elif filt == "failed":
        tasks = [t for t in tasks if t["status"] == "failed"]
    import csv
    from io import StringIO

    buf = StringIO()
    w = csv.writer(buf)
    w.writerow(
        [
            "id",
            "seq",
            "title",
            "detail",
            "status",
            "retry_count",
            "last_error",
            "agent_label",
            "target_room",
            "target_path",
        ]
    )
    for t in tasks:
        agent_label = t["agent_label"] if "agent_label" in t.keys() else None
        target_room = t["target_room"] if "target_room" in t.keys() else None
        target_path = t["target_path"] if "target_path" in t.keys() else None
        w.writerow(
            [
                t["id"],
                t["seq"],
                t["title"],
                t["detail"],
                t["status"],
                t["retry_count"] if "retry_count" in t.keys() else 0,
                t["last_error"] if "last_error" in t.keys() else "",
                agent_label,
                target_room,
                target_path,
            ]
        )
    return HTMLResponse(
        buf.getvalue(),
        media_type="text/csv",
        status_code=200,
    )


app.add_route("/ui/tasks/{room}/export", ui_tasks_export, methods=["GET"])


async def ui_agents_list(request: Request) -> HTMLResponse:
    from .db import list_agents as _list_agents

    include_archived = (
        request.query_params.get("include_archived") or "0"
    ).lower() in {
        "1",
        "true",
        "yes",
        "on",
    }
    rows = _list_agents(include_archived=include_archived)
    agents = [
        {
            "room": row["room"],
            "kind": row["kind"],
            "label": row["label"],
            "path": row["path"],
            "archived": (
                (str(row["archived"]).strip() == "1")
                if "archived" in row.keys()
                else False
            ),
        }
        for row in rows
    ]
    return TEMPLATES.TemplateResponse(
        request,
        "partials/_agents.html",
        {"agents": agents, "include_archived": include_archived},
    )


async def ui_agents_add(request: Request) -> HTMLResponse:
    form = await request.form()
    kind = str(form.get("kind", "dev")).lower()
    label_raw = form.get("label")
    label = label_raw.strip() if label_raw and label_raw.strip() else None
    path_raw = form.get("path")
    path = path_raw.strip() if path_raw and path_raw.strip() else None
    # If creating a DEV agent, allow simple project name creation under
    # FILES_PROJECTS_ROOT.
    if kind == "dev" and path:
        try:
            from .fs import PROJECTS_ROOT, add_repo_to_config
            from .workspaces import _ensure_git_repo as _init_git_repo  # type: ignore

            proj_root = PROJECTS_ROOT
            if proj_root:
                # Bare name -> create under projects root
                if ("/" not in path) and ("\\" not in path):
                    slug = slugify_workspace_name(path)
                    candidate = (proj_root / slug).resolve()
                    if not candidate.exists():
                        candidate.mkdir(parents=True, exist_ok=True)
                        _init_git_repo(candidate)
                    path = str(candidate)
                    try:
                        # Add to repos.json so it appears in Files even if
                        # discovery is off. Use the project dir name/slug for
                        # the Files UI rather than any agent label.
                        add_repo_to_config(path, slug)
                    except Exception:
                        pass
                else:
                    # Absolute path inside projects root, create if missing
                    p = Path(path).expanduser()
                    if p.is_absolute():
                        try:
                            abs_p = p.resolve()
                        except Exception:
                            abs_p = p
                        if str(abs_p).startswith(str(proj_root)) and not abs_p.exists():
                            abs_p.mkdir(parents=True, exist_ok=True)
                            _init_git_repo(abs_p)
                            path = str(abs_p)
                            try:
                                # Prefer the actual directory name for Files UI
                                add_repo_to_config(path, abs_p.name)
                            except Exception:
                                pass
        except Exception:
            pass
        # Prefer the Files base mounted into the PM workspace
        try:
            # Resolve the selected repo path under allowed roots
            repo_root = safe_path(path)
            # Mount/link this repo into the PM workspace (default PM room)
            alias = slugify_workspace_name(repo_root.name or "repo")
            mount_path, _err = _ensure_pm_repo_link("pm", repo_root, alias)
            if mount_path:
                # Use the PM-mounted path so it stays under CODEX_HOME
                path = str(mount_path)
        except Exception:
            # Fall back to raw value; safe_path may reject paths outside roots
            pass
    from .db import add_agent as _add_agent

    room = _add_agent(kind=kind, room=None, label=label, path=path)
    # return JSON so client can decide how to refresh
    return JSONResponse({"room": room, "kind": kind, "label": label, "path": path})


app.add_route("/ui/agents", ui_agents_list, methods=["GET"])
app.add_route("/ui/agents/add", ui_agents_add, methods=["POST"])


async def ui_agent_export(request: Request) -> HTMLResponse:
    room = request.path_params.get("room")
    if not room:
        return JSONResponse({"error": "missing room"}, status_code=400)
    from .db import get_agent as _get_agent
    from .db import timeline_chunk as _timeline
    from .db import timeline_count as _count

    agent = _get_agent(room)
    if not agent:
        return JSONResponse({"error": "agent not found"}, status_code=404)
    total = _count(room)
    data = {
        "agent": {
            "room": agent["room"],
            "kind": agent["kind"],
            "label": agent["label"],
            "path": agent["path"],
        },
        "exported_at": datetime.now(UTC).isoformat(),
        "items": [
            {
                "ts": row["ts"],
                "kind": row["kind"],
                "role": row["role"],
                "type": row["type"],
                "text": row["text"],
                "context": row["context"],
            }
            for row in _timeline(room, skip=0, limit=total)
        ],
    }
    filename = f"agent-{room}-export.json"
    return JSONResponse(
        data,
        media_type="application/json",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


async def ui_agent_archive(request: Request) -> HTMLResponse:
    room = request.path_params.get("room")
    if not room:
        return JSONResponse({"error": "missing room"}, status_code=400)
    if room == "pm":
        return JSONResponse({"error": "cannot archive PM"}, status_code=400)
    from .db import archive_agent as _archive

    _archive(room)
    return JSONResponse({"ok": True, "room": room})


async def ui_agent_delete(request: Request) -> HTMLResponse:
    room = request.path_params.get("room")
    if not room:
        return JSONResponse({"error": "missing room"}, status_code=400)
    if room == "pm":
        return JSONResponse({"error": "cannot delete PM"}, status_code=400)
    from .db import delete_agent as _delete

    _delete(room)
    return JSONResponse({"ok": True, "room": room})


app.add_route("/ui/agents/{room}/export", ui_agent_export, methods=["GET"])
app.add_route("/ui/agents/{room}/archive", ui_agent_archive, methods=["POST"])
app.add_route("/ui/agents/{room}/delete", ui_agent_delete, methods=["POST"])


async def ui_agent_unarchive(request: Request) -> HTMLResponse:
    room = request.path_params.get("room")
    if not room:
        return JSONResponse({"error": "missing room"}, status_code=400)
    from .db import unarchive_agent as _unarchive

    _unarchive(room)
    return JSONResponse({"ok": True, "room": room})


app.add_route("/ui/agents/{room}/unarchive", ui_agent_unarchive, methods=["POST"])


async def ui_login_form(request: Request) -> HTMLResponse:
    return TEMPLATES.TemplateResponse(
        request,
        "login.html",
        {"error": False},
    )


async def ui_login(request: Request) -> HTMLResponse:
    user = os.getenv("BASIC_AUTH_USER")
    pw = os.getenv("BASIC_AUTH_PASS")
    form = await request.form()
    u = str(form.get("username", ""))
    p = str(form.get("password", ""))
    if user and pw and u == user and p == pw:
        token = base64.b64encode(f"{u}:{p}".encode("utf-8")).decode("utf-8")
        resp = HTMLResponse(
            "<meta http-equiv='refresh' content='0;url=/'>", status_code=200
        )
        resp.set_cookie("session", token, httponly=True)
        return resp
    return TEMPLATES.TemplateResponse(request, "login.html", {"error": True})


async def ui_logout(request: Request) -> HTMLResponse:
    resp = HTMLResponse(
        "<meta http-equiv='refresh' content='0;url=/'>", status_code=200
    )
    resp.delete_cookie("session")
    return resp


app.add_route("/login", ui_login_form, methods=["GET"])
app.add_route("/login", ui_login, methods=["POST"])
app.add_route("/logout", ui_logout, methods=["POST"])


async def ui_tasks_page(request: Request) -> HTMLResponse:
    filt = (request.query_params.get("filter") or "all").lower()
    return TEMPLATES.TemplateResponse(request, "tasks_only.html", {"filter": filt})


app.add_route("/tasks", ui_tasks_page, methods=["GET"])


async def ui_admin(request: Request) -> HTMLResponse:
    from .db import failed_tasks as _failed_tasks
    from .db import get_setting as _get_setting
    from .db import list_agents as _list_agents
    from .db import tasks_counts as _tasks_counts

    agent_rooms = [row["room"] for row in _list_agents()]
    rooms: list[str] = []
    if "pm" in agent_rooms:
        rooms.append("pm")
    elif agent_rooms:
        rooms.append(agent_rooms[0])
    else:
        rooms.append("pm")
    if "dev" in agent_rooms:
        rooms.append("dev")

    counts = {room: timeline_count(room) for room in rooms}
    providers = {
        room: _normalize_provider(_get_setting(room, "provider")) for room in rooms
    }
    # pm settings
    pm_max_retry = _get_setting("pm", "pm_max_retry") or os.getenv("PM_MAX_RETRY", "2")
    pm_task_counts = _tasks_counts("pm")
    try:
        failed_page = int(request.query_params.get("failed_page", "1"))
    except ValueError:
        failed_page = 1
    page_size = 5
    offset = max(0, (failed_page - 1) * page_size)
    pm_failed = _failed_tasks("pm", limit=page_size, offset=offset)
    adapter_status = {"up": False, "version": None}
    try:
        import httpx  # type: ignore

        api_base = os.getenv("CODEX_ADAPTER_URL", "http://localhost:8787").rstrip("/")
        local_base = os.getenv("CODEX_LOCAL_URL", "http://localhost:8790").rstrip("/")
        bases = [api_base]
        if local_base not in bases:
            bases.append(local_base)
        with httpx.Client(timeout=0.3) as c:
            for base in bases:
                try:
                    r = c.get(f"{base}/codex/version")
                except Exception:
                    try:
                        r = c.get(f"{base}/health")
                    except Exception:
                        continue
                if r.status_code == 200:
                    adapter_status["up"] = True
                    adapter_status["version"] = r.json().get("version") or base
                    break
    except Exception:
        adapter_status = {"up": False, "version": None}
    return TEMPLATES.TemplateResponse(
        request,
        "admin.html",
        {
            "rooms": rooms,
            "counts": counts,
            "providers": providers,
            "real_apply_enabled": os.getenv("APPLY_REAL", "0") == "1",
            "adapter_status": adapter_status,
            "pm_max_retry": pm_max_retry,
            "pm_task_counts": pm_task_counts,
            "pm_failed": pm_failed,
            "webhook_on": bool(os.getenv("WEBHOOK_URL")),
            "failed_page": failed_page,
            "has_prev": failed_page > 1,
            "has_next": (pm_task_counts.get("failed", 0) > (offset + len(pm_failed))),
        },
    )


app.add_route("/admin", ui_admin, methods=["GET"])


async def ui_pm_settings(request: Request) -> HTMLResponse:
    form = await request.form()
    v = str(form.get("pm_max_retry", "2")).strip()
    try:
        n = int(v)
        if n < 0 or n > 10:
            raise ValueError
    except Exception:
        return HTMLResponse("", status_code=400)
    from .db import set_setting as _set_setting

    _set_setting("pm", "pm_max_retry", str(n))
    return HTMLResponse("", status_code=204)


app.add_route("/ui/pm/settings", ui_pm_settings, methods=["POST"])


def _warn_if_adapter_binary_mismatch() -> None:
    # Best-effort check: compare our desired CODEX_BIN with adapter's resolved path
    desired = (os.getenv("CODEX_BIN") or "").strip()
    base = (os.getenv("CODEX_ADAPTER_URL") or "http://localhost:8787").rstrip("/")
    if not base:
        return
    url = f"{base}/codex/info"
    try:
        with httpx.Client(timeout=1.5) as c:
            r = c.get(url)
            r.raise_for_status()
            info = r.json()
    except Exception:
        return
    resolved = str(info.get("executablePath") or "").strip()
    if desired and resolved and desired != resolved:
        logger.warning(
            "codex binary mismatch: env CODEX_BIN=%s, adapter reports %s",
            desired,
            resolved,
        )


_warn_if_adapter_binary_mismatch()
