from __future__ import annotations

import asyncio
import contextlib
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
        self._client = httpx.AsyncClient(base_url=self.base_url, timeout=None)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def stream_chat(
        self,
        *,
        room: str,
        message: str,
        thread_id: str | None = None,
        workspace: str | None = None,
        sandbox_mode: str | None = None,
        approval_policy: str | None = None,
        model: str | None = None,
        network_access_enabled: bool | None = None,
        # Extended local options (ignored by Codex API adapter)
        profile: str | None = None,
        include_plan_tool: bool | None = None,
        full_auto: bool | None = None,
        danger_bypass: bool | None = None,
        config: list[str] | None = None,
        images: list[str] | None = None,
    ) -> AsyncIterator[dict]:
        payload: dict[str, object] = {
            "room": room,
            "message": message,
        }
        if thread_id:
            payload["threadId"] = thread_id
        if workspace:
            payload["workspace"] = workspace
        if sandbox_mode:
            payload["sandboxMode"] = sandbox_mode
        if approval_policy:
            payload["approvalPolicy"] = approval_policy
        if model:
            payload["model"] = model
        if network_access_enabled is not None:
            payload["networkAccessEnabled"] = network_access_enabled
        async with self._client.stream(
            "POST", "/codex/message/stream", json=payload
        ) as resp:
            resp.raise_for_status()
            async for line in resp.aiter_lines():
                if not line:
                    continue
                if line.startswith(":"):
                    continue
                if line.startswith("data:"):
                    raw = line[len("data:") :].strip()
                    if not raw:
                        continue
                    try:
                        yield json.loads(raw)
                    except json.JSONDecodeError:
                        yield {"type": "log", "text": raw}

    async def cancel_thread(
        self, thread_id: str | None = None, request_id: str | None = None
    ) -> None:
        if not thread_id:
            return
        with contextlib.suppress(Exception):
            await self._client.post(
                "/codex/message/cancel", json={"threadId": thread_id}
            )


class CodexLocalClient:
    def __init__(self, base_url: Optional[str] = None) -> None:
        self.base_url = base_url or os.getenv(
            "CODEX_LOCAL_URL", "http://localhost:8790"
        )
        self._client = httpx.AsyncClient(base_url=self.base_url, timeout=None)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def stream_chat(
        self,
        *,
        room: str,
        message: str,
        thread_id: str | None = None,
        workspace: str | None = None,
        sandbox_mode: str | None = None,
        approval_policy: str | None = None,
        model: str | None = None,
        network_access_enabled: bool | None = None,
        profile: str | None = None,
        include_plan_tool: bool | None = None,
        full_auto: bool | None = None,
        danger_bypass: bool | None = None,
        config: list[str] | None = None,
        images: list[str] | None = None,
        request_id: str | None = None,
    ) -> AsyncIterator[dict]:
        payload: dict[str, object] = {"message": message}
        if thread_id:
            payload["threadId"] = thread_id
        if workspace:
            payload["workspace"] = workspace
        if sandbox_mode:
            payload["sandboxMode"] = sandbox_mode
        if approval_policy:
            payload["approvalPolicy"] = approval_policy
        if model:
            payload["model"] = model
        # Local-only extended options
        if profile:
            payload["profile"] = profile
        if include_plan_tool is not None:
            payload["includePlanTool"] = include_plan_tool
        if full_auto is not None:
            payload["fullAuto"] = full_auto
        if danger_bypass is not None:
            payload["dangerBypass"] = danger_bypass
        if config:
            payload["config"] = config
        if images:
            payload["images"] = images
        if request_id:
            payload["requestId"] = request_id
        async with self._client.stream(
            "POST", "/codex-local/stream", json=payload
        ) as resp:
            resp.raise_for_status()
            async for line in resp.aiter_lines():
                if not line:
                    continue
                if line.startswith(":"):
                    continue
                if line.startswith("data: "):
                    raw = line[len("data: ") :].strip()
                elif line.startswith("data:"):
                    raw = line[len("data:") :].strip()
                else:
                    continue
                if not raw:
                    continue
                try:
                    yield json.loads(raw)
                except json.JSONDecodeError:
                    yield {"type": "log", "text": raw}

    async def cancel_thread(
        self, thread_id: str | None = None, request_id: str | None = None
    ) -> None:
        if not thread_id and not request_id:
            return
        payload = {}
        if thread_id:
            payload["threadId"] = thread_id
        if request_id:
            payload["requestId"] = request_id
        with contextlib.suppress(Exception):
            await self._client.post("/codex-local/cancel", json=payload)


class CodexClientType:
    async def stream_chat(
        self,
        *,
        room: str,
        message: str,
        thread_id: str | None = None,
        workspace: str | None = None,
        sandbox_mode: str | None = None,
        approval_policy: str | None = None,
        model: str | None = None,
        network_access_enabled: bool | None = None,
        profile: str | None = None,
        include_plan_tool: bool | None = None,
        full_auto: bool | None = None,
        danger_bypass: bool | None = None,
        config: list[str] | None = None,
        images: list[str] | None = None,
        request_id: str | None = None,
    ) -> AsyncIterator[dict]:  # pragma: no cover - interface
        raise NotImplementedError

    async def aclose(self) -> None:  # pragma: no cover - default no-op
        return None


_codex_singleton: Optional[CodexClientType] = None
_codex_mode: Optional[str] = None
_codex_local_singleton: Optional[CodexClientType] = None


def _feature_codex_mcp_enabled() -> bool:
    return os.getenv("FEATURE_CODEX_MCP", "0").strip() in {"1", "true", "on"}


def get_codex_client() -> CodexClientType:
    global _codex_singleton, _codex_mode
    use_mcp = _feature_codex_mcp_enabled()
    desired = "mcp" if use_mcp else "legacy"
    if _codex_singleton is None or _codex_mode != desired:
        if _codex_singleton is not None:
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


def get_codex_local_client() -> CodexClientType:
    global _codex_local_singleton
    if _codex_local_singleton is None:
        _codex_local_singleton = CodexLocalClient()
    return _codex_local_singleton
