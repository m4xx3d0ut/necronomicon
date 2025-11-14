from __future__ import annotations

import asyncio
import inspect
import json
import os
from typing import AsyncIterator, Optional

import httpx


class CodexClient:
    def __init__(self, base_url: Optional[str] = None) -> None:
        self.base_url = base_url or os.getenv(
            "CODEX_ADAPTER_URL", "http://localhost:8787"
        )
        self._client = httpx.AsyncClient(base_url=self.base_url, timeout=30.0)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def start_task(
        self, command: str, room: str, path: Optional[str] = None
    ) -> str:
        payload = {"command": command, "room": room}
        if path:
            payload["path"] = path
            payload["cwd"] = path
        resp = await self._client.post("/codex/tasks", json=payload)
        resp.raise_for_status()
        data = resp.json()
        return data["id"]

    async def stream_events(self, task_id: str) -> AsyncIterator[dict]:
        async with self._client.stream("GET", f"/codex/events/{task_id}") as resp:
            resp.raise_for_status()
            async for line in resp.aiter_lines():
                if not line:
                    continue
                if line.startswith(":"):
                    # SSE comment / heartbeat
                    continue
                if line.startswith("data: "):
                    payload = line[len("data: ") :]
                    try:
                        yield json.loads(payload)
                    except json.JSONDecodeError:
                        yield {"type": "log", "text": payload}
                # ignore other SSE fields for MVP


class CodexClientType:
    async def start_task(
        self, command: str, room: str, path: Optional[str] = None
    ) -> str:  # pragma: no cover - interface
        raise NotImplementedError

    async def stream_events(
        self, task_id: str
    ) -> AsyncIterator[dict]:  # pragma: no cover - interface
        raise NotImplementedError

    async def aclose(self) -> None:  # pragma: no cover - default no-op
        return None


_codex_singleton: Optional[CodexClientType] = None
_codex_mode: Optional[str] = None


def _feature_codex_mcp_enabled() -> bool:
    return os.getenv("FEATURE_CODEX_MCP", "0").strip() in {"1", "true", "on"}


def get_codex_client() -> CodexClientType:
    global _codex_singleton, _codex_mode
    use_mcp = _feature_codex_mcp_enabled()
    desired = "mcp" if use_mcp else "legacy"
    if _codex_singleton is None or _codex_mode != desired:
        if _codex_singleton is not None:
            # best-effort cleanup of the previous implementation
            maybe = _codex_singleton.aclose()
            if inspect.isawaitable(maybe):
                try:
                    loop = asyncio.get_running_loop()
                except RuntimeError:
                    asyncio.run(maybe)
                else:
                    loop.create_task(maybe)  # type: ignore[arg-type]
        if use_mcp:
            from .codex_sdk import CodexMCPClient

            _codex_singleton = CodexMCPClient()
        else:
            _codex_singleton = CodexClient()
        _codex_mode = desired
    return _codex_singleton
