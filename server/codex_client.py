from __future__ import annotations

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


_codex_singleton: Optional[CodexClient] = None


def get_codex_client() -> CodexClient:
    global _codex_singleton
    if _codex_singleton is None:
        _codex_singleton = CodexClient()
    return _codex_singleton
