from __future__ import annotations

import asyncio
import atexit
import inspect
import json
import os
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Sequence

import httpx
from httpx import HTTPStatusError

from server.task_registry_stream import build_stream_subscriber

PROTOCOL_VERSION = "2025-11-21"


def _text_block(text: str) -> dict[str, str]:
    return {"type": "text", "text": text}


class StopUpdate(RuntimeError):
    """Raised when a dev update should stop further retries (task done/unknown)."""


def _env_flag(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "on", "yes"}


_DEFAULT_LOG_PATH = Path(
    os.getenv("TASK_REGISTRY_MCP_LOG") or "var/logs/task_registry_mcp.log"
).expanduser()
try:
    _DEFAULT_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
except Exception:
    # Logging must never block startup; fall back to stderr if directory is missing.
    pass

_DEBUG_ENABLED = _env_flag("TASK_REGISTRY_MCP_DEBUG", True)
_DEBUG_LOG_PATH = str(_DEFAULT_LOG_PATH)
_RAW_LOG_ENABLED = _env_flag("TASK_REGISTRY_MCP_RAW", False)


def _debug_log(message: str) -> None:
    if not _DEBUG_ENABLED:
        return
    timestamp = datetime.now().isoformat(timespec="seconds")
    line = f"[mcp-debug {timestamp}] {message}"
    try:
        if _DEBUG_LOG_PATH:
            try:
                with open(_DEBUG_LOG_PATH, "a", encoding="utf-8") as fh:
                    fh.write(line + "\n")
            except Exception:
                sys.stderr.write(line + "\n")
                sys.stderr.flush()
        else:
            sys.stderr.write(line + "\n")
            sys.stderr.flush()
    except Exception:
        # Debug logging must never crash the server.
        pass


def _raw_log(label: str, data: bytes, limit: int = 512) -> None:
    """Optional hexdump for debugging wire framing."""
    if not _RAW_LOG_ENABLED:
        return
    clipped = data[:limit]
    hex_part = clipped.hex()
    try:
        text_part = clipped.decode("utf-8", "replace")
    except Exception:
        text_part = ""
    suffix = "" if len(data) <= limit else f" +{len(data) - limit}b"
    _debug_log(f"{label} len={len(data)} hex={hex_part} text={text_part!r}{suffix}")


class _BaseTaskRegistryAPI:
    """Common init + helpers for sync/async API clients."""

    def __init__(self, base_url: str | None = None, *, timeout: float = 10.0) -> None:
        raw = base_url or os.getenv("TASK_REGISTRY_API_BASE", "http://localhost:8800")
        self.base_url = raw.rstrip("/")
        self._connect_timeout = float(
            os.getenv("TASK_REGISTRY_HTTP_CONNECT_TIMEOUT", "3.0")
        )
        self._read_timeout = float(
            os.getenv("TASK_REGISTRY_HTTP_READ_TIMEOUT", str(timeout))
        )
        self._max_retries = max(0, int(os.getenv("TASK_REGISTRY_HTTP_RETRIES", "2")))
        self._retry_backoff = float(os.getenv("TASK_REGISTRY_HTTP_BACKOFF", "0.4"))
        self._max_retry_sleep = float(os.getenv("TASK_REGISTRY_HTTP_MAX_SLEEP", "5.0"))
        self._slow_log_threshold = float(
            os.getenv("TASK_REGISTRY_HTTP_SLOW_THRESHOLD", "2.0")
        )


class TaskRegistryAPI(_BaseTaskRegistryAPI):
    """Sync helper for MCP tools (kept for compatibility/tests)."""

    def __init__(self, base_url: str | None = None, *, timeout: float = 10.0) -> None:
        super().__init__(base_url, timeout=timeout)
        self._timeout = httpx.Timeout(
            connect=self._connect_timeout,
            read=self._read_timeout,
            write=self._read_timeout,
            pool=5.0,
        )

    def _post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        keys = ",".join(sorted(payload.keys())) or "-"
        attempts = self._max_retries + 1
        last_err: Exception | None = None
        for attempt in range(1, attempts + 1):
            _debug_log(f"HTTP -> {url} keys={keys} attempt={attempt}/{attempts}")
            started = time.perf_counter()
            try:
                resp = httpx.post(url, json=payload, timeout=self._timeout)
                elapsed = time.perf_counter() - started
                _debug_log(f"HTTP <- {url} status={resp.status_code}")
                if elapsed >= self._slow_log_threshold:
                    _debug_log(f"HTTP slow {elapsed:.3f}s {url} (payload keys={keys})")
                resp.raise_for_status()
                return resp.json()
            except HTTPStatusError as exc:
                status = exc.response.status_code if exc.response else None
                retryable = status in {429, 500, 502, 503, 504}
                if retryable and attempt <= self._max_retries:
                    sleep_for = min(
                        self._retry_backoff * attempt,
                        self._max_retry_sleep,
                    )
                    _debug_log(
                        f"HTTP status {status} retrying in {sleep_for:.2f}s ({url})"
                    )
                    time.sleep(sleep_for)
                    last_err = exc
                    continue
                raise
            except httpx.RequestError as exc:
                last_err = exc
                if attempt > self._max_retries:
                    raise
                sleep_for = min(
                    self._retry_backoff * attempt,
                    self._max_retry_sleep,
                )
                _debug_log(f"HTTP transport error retrying in {sleep_for:.2f}s ({exc})")
                time.sleep(sleep_for)
        if last_err:
            raise last_err
        raise RuntimeError("HTTP retries exhausted without error detail")

    def assign_task(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._post("/api/task_registry/pm.assign_task", payload)

    def dev_update(self, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            return self._post("/api/task_registry/dev.task_update", payload)
        except HTTPStatusError as exc:
            if exc.response is not None and exc.response.status_code in {404, 409}:
                try:
                    data = exc.response.json()
                except Exception:
                    data = {}
                msg = data.get("error") or str(exc)
                raise StopUpdate(msg) from exc
            raise

    def confirm_task(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._post("/api/task_registry/pm.confirm_task", payload)

    def copy_from_dev(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._post("/api/task_registry/copy_from_dev", payload)

    def get_task_state(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._post("/api/task_registry/task.get_state", payload)

    def heartbeat(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._post("/api/task_registry/task.heartbeat", payload)

    def list_tasks_for_dev(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._post("/api/task_registry/pm.list_tasks_for_dev", payload)

    def dev_publish_artifacts(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._post("/api/task_registry/dev.publish_artifacts", payload)

    def health(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        return self._post("/api/task_registry/mcp.health", payload or {})


class TaskRegistryAPIAsync(_BaseTaskRegistryAPI):
    """Async helper for MCP tools (preferred for concurrency)."""

    def __init__(self, base_url: str | None = None, *, timeout: float = 10.0) -> None:
        super().__init__(base_url, timeout=timeout)
        self._timeout = httpx.Timeout(
            connect=self._connect_timeout,
            read=self._read_timeout,
            write=self._read_timeout,
            pool=5.0,
        )

    async def _post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        keys = ",".join(sorted(payload.keys())) or "-"
        attempts = self._max_retries + 1
        last_err: Exception | None = None
        for attempt in range(1, attempts + 1):
            _debug_log(f"HTTP -> {url} keys={keys} attempt={attempt}/{attempts}")
            started = time.perf_counter()
            try:
                async with httpx.AsyncClient(timeout=self._timeout) as client:
                    resp = await client.post(url, json=payload)
                elapsed = time.perf_counter() - started
                _debug_log(f"HTTP <- {url} status={resp.status_code}")
                if elapsed >= self._slow_log_threshold:
                    _debug_log(f"HTTP slow {elapsed:.3f}s {url} (payload keys={keys})")
                resp.raise_for_status()
                return resp.json()
            except HTTPStatusError as exc:
                status = exc.response.status_code if exc.response else None
                retryable = status in {429, 500, 502, 503, 504}
                if retryable and attempt <= self._max_retries:
                    sleep_for = min(
                        self._retry_backoff * attempt,
                        self._max_retry_sleep,
                    )
                    _debug_log(
                        f"HTTP status {status} retrying in {sleep_for:.2f}s ({url})"
                    )
                    await asyncio.sleep(sleep_for)
                    last_err = exc
                    continue
                raise
            except httpx.RequestError as exc:
                last_err = exc
                if attempt > self._max_retries:
                    raise
                sleep_for = min(
                    self._retry_backoff * attempt,
                    self._max_retry_sleep,
                )
                _debug_log(f"HTTP transport error retrying in {sleep_for:.2f}s ({exc})")
                await asyncio.sleep(sleep_for)
        if last_err:
            raise last_err
        raise RuntimeError("HTTP retries exhausted without error detail")

    async def assign_task(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._post("/api/task_registry/pm.assign_task", payload)

    async def dev_update(self, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            return await self._post("/api/task_registry/dev.task_update", payload)
        except HTTPStatusError as exc:
            if exc.response is not None and exc.response.status_code in {404, 409}:
                try:
                    data = exc.response.json()
                except Exception:
                    data = {}
                msg = data.get("error") or str(exc)
                raise StopUpdate(msg) from exc
            raise

    async def confirm_task(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._post("/api/task_registry/pm.confirm_task", payload)

    async def copy_from_dev(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._post("/api/task_registry/copy_from_dev", payload)

    async def get_task_state(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._post("/api/task_registry/task.get_state", payload)

    async def heartbeat(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._post("/api/task_registry/task.heartbeat", payload)

    async def list_tasks_for_dev(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._post("/api/task_registry/pm.list_tasks_for_dev", payload)

    async def dev_publish_artifacts(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._post("/api/task_registry/dev.publish_artifacts", payload)

    async def health(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        return await self._post("/api/task_registry/mcp.health", payload or {})


@dataclass
class ToolResult:
    content: list[dict[str, str]]
    is_error: bool = False


class TaskRegistryMCPHandler:
    """Builds tool definitions and executes calls via the TaskRegistry API."""

    def __init__(
        self,
        api: Any | None = None,
        stream=None,
        *,
        max_concurrency: int | None = None,
        call_timeout: float | None = None,
    ) -> None:
        # Prefer async API; fall back to sync wrapped in threads.
        if api is None:
            self._api = TaskRegistryAPIAsync()
            self._api_async = True
        else:
            self._api = api
            self._api_async = inspect.iscoroutinefunction(getattr(api, "health", None))
        base_url = getattr(self._api, "base_url", None)
        self._stream = stream or build_stream_subscriber(
            api_base_url=base_url, log=_debug_log
        )
        self._last_poll: dict[str, float] = {}
        self._last_health_ts: float = 0.0
        self._health_interval = float(
            os.getenv("TASK_REGISTRY_HEALTH_INTERVAL", "120.0")
        )
        self._call_timeout = float(
            os.getenv("TASK_REGISTRY_MCP_CALL_TIMEOUT", call_timeout or 25.0)
        )
        max_workers = max(
            1, int(os.getenv("TASK_REGISTRY_MCP_MAX_CONCURRENCY", max_concurrency or 8))
        )
        self._sem = asyncio.Semaphore(max_workers)

    def tool_definitions(self) -> list[dict[str, Any]]:
        return [
            {
                "name": "pm_assign_task",
                "description": (
                    "Assign or reassign a task to a developer. Use this from the PM "
                    "room whenever a Run Spec block or user request should start a "
                    "new piece of work."
                ),
                "inputSchema": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["task_id", "dev_agent_id", "instructions"],
                    "properties": {
                        "task_id": {
                            "type": "string",
                            "description": "Stable task identifier, e.g. task:3.",
                        },
                        "dev_agent_id": {
                            "type": "string",
                            "description": "DEV room name (dev, dev1, etc.).",
                        },
                        "instructions": {
                            "type": "string",
                            "description": "Concrete instructions for the DEV agent.",
                        },
                        "summary": {
                            "type": "string",
                            "description": "One line summary for the task list.",
                        },
                        "title": {"type": "string"},
                        "detail": {"type": "string"},
                        "spec_snippet": {"type": "string"},
                        "source_doc": {"type": "string"},
                        "ordinal": {"type": "integer"},
                        "metadata": {"type": "object"},
                    },
                },
            },
            {
                "name": "pm_copy_from_dev",
                "description": (
                    "Copy files or directories from a DEV workspace into the PM "
                    "workspace for integration or testing."
                ),
                "inputSchema": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["dev_room", "source_path", "dest_path"],
                    "properties": {
                        "dev_room": {
                            "type": "string",
                            "description": "DEV room (dev, dev0, etc.).",
                        },
                        "source_path": {
                            "type": "string",
                            "description": (
                                "Path relative to the DEV workspace to copy"
                            ),
                        },
                        "dest_path": {
                            "type": "string",
                            "description": (
                                "Destination path under the PM workspace to copy"
                            ),
                        },
                        "overwrite": {
                            "type": "boolean",
                            "description": "Whether to overwrite existing data.",
                        },
                    },
                },
            },
            {
                "name": "dev_task_update",
                "description": (
                    "DEV heartbeat channel. Use status 'in_progress' for checkpoints,"
                    " 'blocked' when waiting on PM, and 'ready_for_review' once"
                    " work+tests are complete."
                ),
                "inputSchema": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["task_id", "status", "summary"],
                    "properties": {
                        "task_id": {
                            "type": "string",
                            "description": "Stable task identifier, e.g. task:3.",
                        },
                        "status": {
                            "type": "string",
                            "description": (
                                "in_progress, blocked, ready_for_review, "
                                "done, failed"
                            ),
                        },
                        "summary": {
                            "type": "string",
                            "description": (
                                "One-line description of progress or " "blockers."
                            ),
                        },
                        "details": {"type": "string"},
                        "actor_room": {"type": "string"},
                        "actor_kind": {"type": "string"},
                        "evidence": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "required": ["type", "content"],
                                "properties": {
                                    "type": {"type": "string"},
                                    "content": {"type": "string"},
                                },
                            },
                        },
                    },
                },
            },
            {
                "name": "pm_confirm_task",
                "description": (
                    "Call from the PM room after reviewing a DEV update. Use"
                    " decision=accepted to mark the task done or"
                    " decision=changes_requested to send it back to DEV."
                ),
                "inputSchema": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["task_id", "decision"],
                    "properties": {
                        "task_id": {"type": "string"},
                        "decision": {
                            "type": "string",
                            "description": "accepted or changes_requested",
                        },
                        "notes": {"type": "string"},
                        "actor_room": {"type": "string"},
                        "actor_kind": {"type": "string"},
                    },
                },
            },
            {
                "name": "task_registry_health",
                "description": "Simple health check for the task registry MCP server.",
                "inputSchema": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {},
                },
            },
            {
                "name": "task_get_state",
                "description": (
                    "Fetch a single task by task_id, optionally including recent"
                    " history entries."
                ),
                "inputSchema": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["task_id"],
                    "properties": {
                        "task_id": {"type": "string"},
                        "history_limit": {
                            "type": "integer",
                            "description": "Number of history entries to include.",
                        },
                    },
                },
            },
            {
                "name": "task_heartbeat",
                "description": (
                    "Lightweight state + liveness ping for long-running work. "
                    "Returns current task state, last_seq, last_update_ts, and"
                    " server time without blocking."
                ),
                "inputSchema": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["task_id"],
                    "properties": {
                        "task_id": {"type": "string"},
                        "history_limit": {
                            "type": "integer",
                            "description": (
                                "Number of history entries to include (default 1)."
                            ),
                        },
                    },
                },
            },
            {
                "name": "task_wait_for_state",
                "description": (
                    "Block until a task reaches one of the target states (or timeout)."
                ),
                "inputSchema": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["task_id", "states"],
                    "properties": {
                        "task_id": {"type": "string"},
                        "states": {
                            "oneOf": [
                                {"type": "string"},
                                {"type": "array", "items": {"type": "string"}},
                            ]
                        },
                        "timeout_seconds": {"type": "number"},
                        "interval_seconds": {"type": "number"},
                        "history_limit": {"type": "integer"},
                    },
                },
            },
            {
                "name": "pm_list_tasks_for_dev",
                "description": (
                    "List tasks assigned to a DEV agent, optionally filtering by"
                    " state."
                ),
                "inputSchema": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["dev_room"],
                    "properties": {
                        "dev_room": {"type": "string"},
                        "states": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Filter by task states.",
                        },
                        "limit": {"type": "integer"},
                        "history_limit": {
                            "type": "integer",
                            "description": "History entries per task (default 3).",
                        },
                    },
                },
            },
            {
                "name": "dev_publish_artifacts",
                "description": (
                    "DEV-side helper to copy one or more workspace paths into the PM"
                    " workspace (wraps pm_copy_from_dev)."
                ),
                "inputSchema": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["task_id", "paths"],
                    "properties": {
                        "task_id": {"type": "string"},
                        "paths": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "List of paths relative to DEV workspace.",
                        },
                        "dev_room": {"type": "string"},
                        "dest_prefix": {
                            "type": "string",
                            "description": (
                                "Destination prefix under PM workspace. Defaults to"
                                " review/<task_id>/"
                            ),
                        },
                        "overwrite": {"type": "boolean"},
                    },
                },
            },
        ]

    async def call_tool_async(
        self, name: str, arguments: dict[str, Any] | None
    ) -> ToolResult:
        args = arguments or {}
        start = time.perf_counter()
        err: str | None = None
        _debug_log(f"tool {name} args_keys={','.join(sorted(args.keys())) or '-'}")
        try:
            async with self._sem:
                result = await asyncio.wait_for(
                    self._call_tool_inner(name, args), timeout=self._call_timeout
                )
                return result
        except asyncio.TimeoutError:
            err = f"tool {name} timed out after {self._call_timeout:.1f}s"
            return ToolResult([_text_block(err)], is_error=True)
        except httpx.HTTPStatusError as exc:
            message = self._format_http_error(name, exc)
            err = message
            return ToolResult([_text_block(message)], is_error=True)
        except httpx.RequestError as exc:
            message = f"HTTP error calling {name}: {exc}"
            err = message
            return ToolResult([_text_block(message)], is_error=True)
        except ValueError as exc:
            err = str(exc)
            return ToolResult([_text_block(err)], is_error=True)
        finally:
            elapsed = time.perf_counter() - start
            _debug_log(f"tool {name} complete err={bool(err)} elapsed={elapsed:.3f}s")

    def call_tool(self, name: str, arguments: dict[str, Any] | None) -> ToolResult:
        """Sync wrapper for compatibility (tests, legacy paths)."""

        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        if loop and loop.is_running():
            raise RuntimeError(
                "call_tool cannot be used inside an active event loop; "
                "use call_tool_async instead."
            )
        return asyncio.run(self.call_tool_async(name, arguments))

    async def _call_tool_inner(self, name: str, args: dict[str, Any]) -> ToolResult:
        preflight = (
            await self._ensure_backend_health()
            if name != "task_registry_health"
            else None
        )
        if preflight is not None:
            return preflight
        if name == "pm_assign_task":
            payload = self._build_assign_payload(args)
            data = await self._api_call(self._api.assign_task, payload)
            task = data.get("task", {})
            text = self._format_success(
                "pm_assign_task",
                task,
                extra="Assigned to {}".format(payload["dev_agent_id"]),
            )
            return ToolResult([_text_block(text)])
        if name == "pm_copy_from_dev":
            payload = self._build_copy_payload(args)
            data = await self._api_call(self._api.copy_from_dev, payload)
            text = (
                f"pm.copy_from_dev copied {data.get('copied')} from "
                f"{payload['source_path']} to {payload['dest_path']}"
            )
            return ToolResult([_text_block(text)])
        if name == "dev_task_update":
            payload = self._build_update_payload(args)
            try:
                data = await self._api_call(self._api.dev_update, payload)
                summary = payload.get("summary", "update")
                text = self._format_success(
                    "dev_task_update",
                    data.get("task", {}),
                    extra=summary,
                )
                return ToolResult([_text_block(text)])
            except StopUpdate as exc:
                message = (
                    "dev_task_update stopped: task is closed or unknown. " f"{exc}"
                )
                return ToolResult([_text_block(message)], is_error=True)
        if name == "pm_confirm_task":
            payload = self._build_confirm_payload(args)
            data = await self._api_call(self._api.confirm_task, payload)
            text = self._format_success(
                "pm_confirm_task",
                data.get("task", {}),
                extra=payload.get("decision", "decision"),
            )
            return ToolResult([_text_block(text)])
        if name == "task_get_state":
            # Client-side debounce to reduce polling load.
            task_id = str(args.get("task_id") or "").strip()
            now = time.time()
            last = self._last_poll.get(task_id)
            if task_id and last and now - last < 5.0:
                text = f"task_get_state -> {task_id} [debounced]"
                return ToolResult([_text_block(text)])
            payload = self._build_state_payload(args)
            try:
                data = await self._api_call(self._api.get_task_state, payload)
            except HTTPStatusError as exc:  # type: ignore[name-defined]
                # Gracefully surface rate limits without crashing callers.
                status = exc.response.status_code if exc.response else "error"
                msg = f"HTTP error calling task_get_state: {status} {exc}"
                return ToolResult([_text_block(msg)], is_error=True)
            text = self._format_success("task_get_state", data.get("task", {}))
            if task_id:
                self._last_poll[task_id] = time.time()
            return ToolResult([_text_block(text)])
        if name == "task_heartbeat":
            payload = self._build_heartbeat_payload(args)
            data = await self._api_call(self._api.heartbeat, payload)
            task = data.get("task", {})
            resume = data.get("resume", {}) or {}
            extra = (
                f"last_seq={resume.get('last_seq', 0)} "
                f"last_ts={resume.get('last_update_ts')}"
            )
            text = self._format_success("task_heartbeat", task, extra=extra)
            return ToolResult([_text_block(text)])
        if name == "pm_list_tasks_for_dev":
            payload = self._build_list_payload(args)
            data = await self._api_call(self._api.list_tasks_for_dev, payload)
            tasks = data.get("tasks") or []
            task_ids = [t.get("task_id") for t in tasks if t.get("task_id")]
            preview = ", ".join(task_ids[:3])
            suffix = f": {preview}" if preview else ""
            text = (
                f"pm_list_tasks_for_dev -> {len(tasks)} task(s) for "
                f"{payload['dev_room']}{suffix}"
            )
            return ToolResult([_text_block(text)])
        if name == "task_wait_for_state":
            payload = self._build_wait_payload(args)
            targets = set(payload["states"])
            interval = payload["interval_seconds"]
            timeout = payload["timeout_seconds"]
            start = time.perf_counter()
            deadline = start + timeout
            last_text = None
            last_resume: dict[str, Any] = {}
            backoff = interval
            stream_budget = min(
                timeout,
                float(os.getenv("TASK_REGISTRY_STREAM_GRACE", "2")),
            )
            if self._stream:
                try:
                    match = await self._stream.wait_for_state(
                        payload["task_id"], list(targets), timeout=stream_budget
                    )
                except Exception as exc:  # pragma: no cover - defensive
                    _debug_log(f"task_wait_for_state stream error: {exc}")
                    match = None
                if match:
                    text = self._format_success("task_get_state", match)
                    return ToolResult([_text_block(text)])
            if time.perf_counter() >= deadline:
                return ToolResult(
                    [
                        _text_block(
                            f"task_wait_for_state timeout after "
                            f"{timeout:.1f}s; no stream match"
                        )
                    ],
                    is_error=True,
                )
            while True:
                state_payload = {
                    "task_id": payload["task_id"],
                    "history_limit": payload.get("history_limit"),
                }
                try:
                    data = await self._api_call(self._api.get_task_state, state_payload)
                    backoff = interval  # reset after a success
                except HTTPStatusError as exc:  # type: ignore[name-defined]
                    status = exc.response.status_code if exc.response else "error"
                    if status in {429, 500, 502, 503, 504}:
                        # Back off but keep waiting until timeout is hit.
                        if time.perf_counter() >= deadline:
                            msg = (
                                f"task_wait_for_state timeout after "
                                f"{timeout:.1f}s; last error {status}"
                            )
                            return ToolResult([_text_block(msg)], is_error=True)
                        backoff = min(max(backoff * 2, interval), 30.0)
                        sleep_for = min(
                            backoff, max(0.0, deadline - time.perf_counter())
                        )
                        await asyncio.sleep(sleep_for)
                        continue
                    message = self._format_http_error("task_wait_for_state", exc)
                    return ToolResult([_text_block(message)], is_error=True)
                task = data.get("task", {})
                state = (task.get("state") or "").lower()
                last_text = self._format_success("task_get_state", task)
                history = task.get("history") or []
                if history:
                    latest = history[-1] or {}
                    last_resume = {
                        "last_seq": latest.get("seq"),
                        "last_ts": latest.get("created_ts"),
                        "state": state,
                    }
                else:
                    last_resume = {
                        "last_seq": None,
                        "last_ts": task.get("last_update_ts"),
                        "state": state,
                    }
                if state in targets:
                    return ToolResult([_text_block(last_text)])
                if time.perf_counter() >= deadline:
                    return ToolResult(
                        [
                            _text_block(
                                f"task_wait_for_state timeout after "
                                f"{timeout:.1f}s; last state {state}; "
                                f"hint retry_in={backoff:.1f}s "
                                f"last_seq={last_resume.get('last_seq')} "
                                f"last_ts={last_resume.get('last_ts')}"
                            )
                        ],
                        is_error=True,
                    )
                sleep_for = min(interval, max(0.0, deadline - time.perf_counter()))
                await asyncio.sleep(sleep_for)
        if name == "dev_publish_artifacts":
            payload = self._build_publish_payload(args)
            data = await self._api_call(self._api.dev_publish_artifacts, payload)
            text = (
                "dev_publish_artifacts -> copied "
                f"{data.get('copied', 0)} "
                f"(failed {data.get('failed', 0)}) to "
                f"{data.get('dest_prefix', 'pm')}"
            )
            return ToolResult([_text_block(text)])
        if name == "task_registry_health":
            data = await self._api_call(self._api.health, {})
            status = data.get("status", "unknown")
            return ToolResult([_text_block(f"task_registry_health -> {status}")])
        raise ValueError(f"Unknown tool: {name}")

    def _require(self, args: dict[str, Any], fields: Iterable[str]) -> None:
        missing = [field for field in fields if not args.get(field)]
        if missing:
            raise ValueError(f"Missing required fields: {', '.join(missing)}")

    def _build_assign_payload(self, args: dict[str, Any]) -> dict[str, Any]:
        self._require(args, ["task_id", "dev_agent_id", "instructions"])
        payload = {
            "task_id": str(args["task_id"]),
            "dev_agent_id": str(args["dev_agent_id"]),
            "instructions": str(args["instructions"]),
        }
        for key in (
            "summary",
            "title",
            "detail",
            "spec_snippet",
            "source_doc",
            "ordinal",
            "metadata",
            "pm_room",
        ):
            if key in args and args[key] is not None:
                payload[key] = args[key]
        return payload

    def _build_update_payload(self, args: dict[str, Any]) -> dict[str, Any]:
        self._require(args, ["task_id", "status", "summary"])
        payload = {
            "task_id": str(args["task_id"]),
            "status": str(args["status"]),
            "summary": str(args["summary"]),
        }
        for key in ("details", "actor_room", "actor_kind", "evidence"):
            if key in args and args[key] is not None:
                payload[key] = args[key]
        return payload

    def _build_confirm_payload(self, args: dict[str, Any]) -> dict[str, Any]:
        self._require(args, ["task_id", "decision"])
        payload = {
            "task_id": str(args["task_id"]),
            "decision": str(args["decision"]),
        }
        for key in ("notes", "actor_room", "actor_kind"):
            if key in args and args[key] is not None:
                payload[key] = args[key]
        return payload

    def _build_copy_payload(self, args: dict[str, Any]) -> dict[str, Any]:
        self._require(args, ["dev_room", "source_path", "dest_path"])
        source_raw = str(args["source_path"]).strip()
        source = self._normalize_dev_path(source_raw)
        dest = str(args["dest_path"]).strip()
        payload = {
            "dev_room": str(args["dev_room"]),
            "source_path": source,
            "dest_path": dest,
        }
        if args.get("overwrite") is not None:
            payload["overwrite"] = bool(args["overwrite"])
        return payload

    @staticmethod
    def _normalize_dev_path(path: str) -> str:
        """
        Accept common PM-side prefixes (e.g., 'repos/<repo>/…') and strip leading
        slashes so the API always receives a path relative to the DEV workspace.
        """
        cleaned = path.lstrip("./").lstrip("/")
        parts = cleaned.split("/")
        if len(parts) >= 3 and parts[0] == "repos":
            # Drop "repos/<repo>/" prefix that appears when using PM workspace
            cleaned = "/".join(parts[2:])
        return cleaned

    @staticmethod
    def _format_http_error(name: str, exc: httpx.HTTPStatusError) -> str:
        status = exc.response.status_code if getattr(exc, "response", None) else "error"
        detail: str
        if exc.response is not None:
            try:
                data = exc.response.json()
                detail = data.get("error") or str(data)
            except Exception:
                detail = exc.response.text or str(exc)
        else:
            detail = str(exc)
        return f"HTTP error calling {name}: {status} {detail}"

    def _build_state_payload(self, args: dict[str, Any]) -> dict[str, Any]:
        self._require(args, ["task_id"])
        payload = {"task_id": str(args["task_id"])}
        if args.get("history_limit") is not None:
            payload["history_limit"] = int(args["history_limit"])
        return payload

    def _build_heartbeat_payload(self, args: dict[str, Any]) -> dict[str, Any]:
        payload = self._build_state_payload(args)
        if payload.get("history_limit") is None:
            payload["history_limit"] = 1
        return payload

    def _build_wait_payload(self, args: dict[str, Any]) -> dict[str, Any]:
        self._require(args, ["task_id", "states"])
        states_arg = args["states"]
        if isinstance(states_arg, str):
            states = [s.strip().lower() for s in states_arg.split(",") if s.strip()]
        elif isinstance(states_arg, Sequence):
            states = [str(s).strip().lower() for s in states_arg if str(s).strip()]
        else:
            raise ValueError("states must be a string or list")
        if not states:
            raise ValueError("states must include at least one target state")
        raw_timeout = float(args.get("timeout_seconds") or 45.0)
        timeout = min(raw_timeout, 55.0)  # stay under the 60s MCP RPC cap
        interval = float(args.get("interval_seconds") or 2.0)
        history_limit = (
            int(args["history_limit"]) if args.get("history_limit") is not None else 1
        )
        return {
            "task_id": str(args["task_id"]),
            "states": states,
            "timeout_seconds": timeout,
            "interval_seconds": max(2.0, interval),
            "history_limit": history_limit if history_limit > 0 else None,
        }

    def _build_list_payload(self, args: dict[str, Any]) -> dict[str, Any]:
        self._require(args, ["dev_room"])
        payload = {"dev_room": str(args["dev_room"])}
        if args.get("states") is not None:
            states_arg = args["states"]
            if isinstance(states_arg, str):
                states = [s.strip() for s in states_arg.split(",") if s.strip()]
            elif isinstance(states_arg, Sequence):
                states = [str(s) for s in states_arg if str(s).strip()]
            else:
                raise ValueError("states must be a list or comma-separated string")
            if states:
                payload["states"] = states
        if args.get("limit") is not None:
            payload["limit"] = int(args["limit"])
        if args.get("history_limit") is not None:
            payload["history_limit"] = int(args["history_limit"])
        return payload

    def _build_publish_payload(self, args: dict[str, Any]) -> dict[str, Any]:
        self._require(args, ["task_id", "paths"])
        raw_paths = args.get("paths")
        if not isinstance(raw_paths, Sequence) or isinstance(raw_paths, (str, bytes)):
            raise ValueError("paths must be a list of relative paths")
        paths = [str(p).strip() for p in raw_paths if str(p).strip()]
        if not paths:
            raise ValueError("paths must include at least one entry")
        payload: dict[str, Any] = {"task_id": str(args["task_id"]), "paths": paths}
        for key in ("dev_room", "dest_prefix"):
            if args.get(key):
                payload[key] = str(args[key])
        if args.get("overwrite") is not None:
            payload["overwrite"] = bool(args["overwrite"])
        return payload

    def _format_success(
        self, tool_name: str, task: dict[str, Any], *, extra: str | None = None
    ) -> str:
        task_id = task.get("task_id") or task.get("id") or "task"
        state = task.get("state") or task.get("status") or ""
        summary = f"{tool_name} -> {task_id}"
        if state:
            summary += f" [{state}]"
        if extra:
            summary += f" — {extra}"
        return summary

    async def _api_call(
        self, func: callable, payload: dict[str, Any]
    ) -> dict[str, Any]:
        """Call sync or async API without blocking the event loop."""

        if inspect.iscoroutinefunction(func):
            try:
                result = await func(payload)
            except TypeError:
                result = await func()
            return result

        def _sync_call():
            try:
                return func(payload)
            except TypeError:
                return func()

        result = await asyncio.to_thread(_sync_call)
        if inspect.isawaitable(result):  # pragma: no cover - defensive
            return await result
        return result

    async def _ensure_backend_health(self) -> ToolResult | None:
        if self._health_interval <= 0:
            return None
        now = time.time()
        if now - self._last_health_ts < self._health_interval:
            return None
        try:
            data = await self._api_call(self._api.health, {})
            status = data.get("status", "unknown")
            self._last_health_ts = now
            if status != "ok":
                text = f"task_registry_health -> {status}"
                return ToolResult([_text_block(text)], is_error=True)
        except Exception as exc:  # pragma: no cover - defensive
            self._last_health_ts = now
            text = f"task_registry_health failed: {exc}"
            return ToolResult([_text_block(text)], is_error=True)
        return None


class MCPAsyncStdioServer:
    def __init__(self, handler: TaskRegistryMCPHandler) -> None:
        self._handler = handler
        self._shutdown = False
        self._log = _debug_log
        # Assume LSP-style headers until we see bare JSON.
        self._use_headers = True
        self._write_lock = asyncio.Lock()
        self._tasks: set[asyncio.Task] = set()

    async def serve(self) -> None:
        self._log("stdio server started")
        loop = asyncio.get_running_loop()
        try:
            while not self._shutdown:
                message = await loop.run_in_executor(None, self._read_message)
                if message is None:
                    break
                task = asyncio.create_task(self._dispatch(message))
                self._tasks.add(task)
                task.add_done_callback(self._tasks.discard)
        finally:
            if self._tasks:
                await asyncio.gather(*self._tasks, return_exceptions=True)
            sys.stdout.flush()
            self._log("stdio server stopped")

    async def _dispatch(self, message: dict[str, Any]) -> None:
        response = await self._handle_message(message)
        if response is not None:
            await self._write_message_async(response)

    async def _handle_message(self, message: dict[str, Any]) -> dict[str, Any] | None:
        method = message.get("method")
        msg_id = message.get("id")
        self._log(f"rpc <- {method} id={msg_id}")
        try:
            if method == "initialize":
                resp = self._respond(
                    msg_id,
                    result={
                        "protocolVersion": PROTOCOL_VERSION,
                        "serverInfo": {
                            "name": "task_registry",
                            "title": "Task Registry MCP",
                            "version": "1.0.0",
                        },
                        "capabilities": {"tools": {"listChanged": False}},
                        "instructions": (
                            "Task registry MCP server exposing pm_assign_task, "
                            "dev_task_update, and pm_confirm_task."
                        ),
                    },
                )
                self._log(f"rpc -> {method} id={msg_id} ok")
                return resp
            if method == "tools/list":
                tools = self._handler.tool_definitions()
                resp = self._respond(msg_id, result={"tools": tools})
                self._log(f"rpc -> {method} id={msg_id} ok")
                return resp
            if method == "tools/call":
                params = message.get("params") or {}
                name = params.get("name")
                if not name:
                    raise ValueError("tools/call missing tool name")
                args = params.get("arguments")
                result = await self._handler.call_tool_async(name, args)
                payload = {"content": result.content, "isError": result.is_error}
                resp = self._respond(msg_id, result=payload)
                self._log(
                    f"rpc -> {method} id={msg_id} tool={name} "
                    f"error={result.is_error}"
                )
                return resp
            if method == "ping":
                resp = self._respond(msg_id, result={})
                self._log(f"rpc -> {method} id={msg_id} ok")
                return resp
            if method == "shutdown":
                self._shutdown = True
                resp = self._respond(msg_id, result={})
                self._log(f"rpc -> {method} id={msg_id} ok (shutdown)")
                return resp
            if method == "resources/list":
                resp = self._respond(msg_id, result={"resources": []})
                self._log(f"rpc -> {method} id={msg_id} ok (empty)")
                return resp
            if method == "resources/templates/list":
                resp = self._respond(msg_id, result={"resourceTemplates": []})
                self._log(f"rpc -> {method} id={msg_id} ok (empty)")
                return resp
            if method == "notifications/initialized":
                return None
            if method == "notifications/progress":
                return None
            if msg_id is None:
                return None
            resp = self._respond(
                msg_id,
                error={
                    "code": -32601,
                    "message": f"Method {method} not implemented",
                },
            )
            self._log(f"rpc -> {method} id={msg_id} not-implemented")
            return resp
        except Exception as exc:  # pragma: no cover - defensive safeguard
            if msg_id is None:
                return None
            self._log(f"rpc -> {method} id={msg_id} error={exc}")
            return self._respond(
                msg_id,
                error={"code": -32002, "message": f"Server error: {exc}"},
            )

    def _read_message(self) -> dict[str, Any] | None:
        headers: dict[str, str] = {}

        # Read first line; handle newline-delimited JSON (rmcp client change)
        line = sys.stdin.buffer.readline()
        if not line:
            self._log("rpc <- EOF")
            return None
        _raw_log("stdin line", line)
        stripped = line.strip()

        # If the client streams JSON messages without Content-Length headers,
        # accept the single-line JSON payload directly and switch framing mode.
        if stripped.startswith((b"{", b"[")):
            self._use_headers = False
            try:
                return json.loads(stripped.decode("utf-8"))
            except Exception as exc:  # pragma: no cover - defensive
                self._log(f"rpc <- json-decode error: {exc}")
                return None

        # Otherwise parse LSP-style headers until blank line.
        while True:
            if not stripped:
                break
            if b":" in stripped:
                key, value = stripped.split(b":", 1)
                headers[key.decode("ascii", "ignore").lower()] = value.decode(
                    "utf-8", "ignore"
                ).strip()
            line = sys.stdin.buffer.readline()
            if not line:
                self._log("rpc <- EOF")
                return None
            _raw_log("stdin line", line)
            stripped = line.strip()

        length_str = headers.get("content-length")
        if not length_str:
            self._log("rpc <- missing content-length header")
            return None
        length = int(length_str)
        body = sys.stdin.buffer.read(length)
        if not body:
            self._log("rpc <- empty body")
            return None
        _raw_log("stdin body", body)
        return json.loads(body.decode("utf-8"))

    async def _write_message_async(self, payload: dict[str, Any]) -> None:
        loop = asyncio.get_running_loop()
        async with self._write_lock:
            await loop.run_in_executor(None, self._write_message, payload)

    def _write_message(self, payload: dict[str, Any]) -> None:
        data = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        if self._use_headers:
            header = f"Content-Length: {len(data)}\r\n\r\n".encode("ascii")
            sys.stdout.buffer.write(header)
            sys.stdout.buffer.write(data)
            sys.stdout.buffer.flush()
            _raw_log("stdout body", data)
            self._log(f"rpc -> wrote {len(data)} bytes")
        else:
            sys.stdout.buffer.write(data + b"\n")
            sys.stdout.buffer.flush()
            _raw_log("stdout body (newline)", data)
            self._log(f"rpc -> wrote {len(data)} bytes (newline)")

    def _respond(
        self,
        msg_id: Any,
        *,
        result: dict[str, Any] | None = None,
        error: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        response: dict[str, Any] = {"jsonrpc": "2.0", "id": msg_id}
        if error is not None:
            response["error"] = error
        else:
            response["result"] = result or {}
        return response


def run_stdio_server() -> None:
    """Legacy sync entrypoint (wraps async server)."""

    async def _runner() -> None:
        handler = TaskRegistryMCPHandler()
        server = MCPAsyncStdioServer(handler)
        atexit.register(lambda: _debug_log("run_stdio_server exit (atexit)"))
        await server.serve()

    try:
        asyncio.run(_runner())
    except Exception as exc:  # pragma: no cover - keep process visible
        _debug_log(f"stdio server crashed: {exc}")
        raise
