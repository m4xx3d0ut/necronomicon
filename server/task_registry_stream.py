from __future__ import annotations

import asyncio
import json
import os
import time
from typing import Callable, Iterable, Optional, Sequence, Tuple

import httpx


def _env_flag(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "on", "yes"}


def _default_stream_url(base_url: str | None) -> Optional[str]:
    explicit = os.getenv("TASK_REGISTRY_STREAM_URL")
    if explicit:
        return explicit.strip()
    base_raw = explicit or base_url or os.getenv("TASK_REGISTRY_API_BASE") or ""
    base = base_raw.strip()
    if not base:
        return None
    return base.rstrip("/") + "/api/task_registry/stream"


class TaskRegistryStreamSubscriber:
    """Lightweight SSE subscriber for task_registry events."""

    def __init__(
        self,
        stream_url: str | None = None,
        *,
        enabled: bool | None = None,
        client_factory: Callable[[], httpx.AsyncClient] | None = None,
        log: Callable[[str], None] | None = None,
        connect_timeout: float | None = None,
        backoff_initial: float = 1.0,
        backoff_max: float = 10.0,
    ) -> None:
        self.stream_url = stream_url
        self._log = log or (lambda _msg: None)
        self._enabled = (
            enabled
            if enabled is not None
            else _env_flag("TASK_REGISTRY_STREAM_ENABLED", True)
        )
        self._connect_timeout = connect_timeout or 1.5
        self._backoff_initial = max(0.2, backoff_initial)
        self._backoff_max = max(self._backoff_initial, backoff_max)
        self._client_factory = client_factory

    def _client(self) -> httpx.AsyncClient:
        timeout = httpx.Timeout(
            connect=self._connect_timeout,
            read=None,
            write=None,
            pool=None,
        )
        return httpx.AsyncClient(timeout=timeout)

    async def _iter_events(
        self, client: httpx.AsyncClient
    ) -> asyncio.AsyncIterator[tuple[str | None, str]]:
        assert self.stream_url
        async with client.stream("GET", self.stream_url, timeout=None) as resp:
            resp.raise_for_status()
            data_lines: list[str] = []
            event_name: str | None = None
            async for raw_line in resp.aiter_lines():
                if raw_line is None:
                    continue
                line = raw_line.strip()
                if not line:
                    if data_lines:
                        yield event_name, "\n".join(data_lines)
                    data_lines = []
                    event_name = None
                    continue
                if line.startswith(":"):
                    continue
                if line.startswith("event:"):
                    event_name = line[len("event:") :].strip() or None
                elif line.startswith("data:"):
                    data_lines.append(line[len("data:") :].strip())

    async def wait_for_state(
        self,
        task_id: str,
        states: Sequence[str] | Iterable[str],
        *,
        timeout: float,
    ) -> Optional[dict]:
        """Block on the SSE stream until task_id hits one of the target states."""

        if not self._enabled:
            return None
        if not self.stream_url:
            return None
        target_states = {str(s).lower() for s in states}
        start = asyncio.get_running_loop().time()
        deadline = start + max(0.1, timeout)
        attempt = 0
        client = (self._client_factory or self._client)()
        try:
            while True:
                remaining = deadline - asyncio.get_running_loop().time()
                if remaining <= 0:
                    return None
                try:
                    async for event_name, data in self._iter_events(client):
                        if asyncio.get_running_loop().time() >= deadline:
                            return None
                        if event_name and event_name != "task":
                            continue
                        try:
                            payload = json.loads(data)
                        except Exception:
                            continue
                        if payload.get("type") != "task_registry":
                            continue
                        task = payload.get("task") or {}
                        tid = task.get("task_id") or task.get("id")
                        if str(tid or "").strip() != task_id:
                            continue
                        state = str(task.get("state") or "").lower()
                        if state in target_states:
                            return task
                    attempt += 1
                except httpx.HTTPStatusError as exc:
                    status = (
                        exc.response.status_code if exc.response is not None else "err"
                    )
                    self._log(f"task stream status error {status}")
                except httpx.RequestError as exc:
                    self._log(f"task stream request error: {exc}")
                backoff = min(
                    self._backoff_initial * (2 ** max(0, attempt - 1)),
                    self._backoff_max,
                )
                sleep_for = min(backoff, max(0.0, deadline - time.perf_counter()))
                if sleep_for <= 0:
                    return None
                await asyncio.sleep(sleep_for)
        finally:
            try:
                await client.aclose()
            except Exception:
                pass

    def wait_for_state_sync(
        self, task_id: str, states: Sequence[str], *, timeout: float
    ) -> Tuple[Optional[dict], float]:
        """Synchronous wrapper used by MCP handler; returns (task, elapsed)."""

        start = time.perf_counter()
        try:
            result = asyncio.run(self.wait_for_state(task_id, states, timeout=timeout))
        except RuntimeError:
            # Event loop already running; skip SSE path.
            result = None
        elapsed = time.perf_counter() - start
        return result, elapsed


def build_stream_subscriber(
    *,
    api_base_url: str | None = None,
    log: Callable[[str], None] | None = None,
) -> TaskRegistryStreamSubscriber:
    url = _default_stream_url(api_base_url)
    return TaskRegistryStreamSubscriber(stream_url=url, log=log)
