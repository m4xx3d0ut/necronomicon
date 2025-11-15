from __future__ import annotations

import asyncio
import os
import uuid
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any, AsyncIterator, Iterable

from openai.types.responses import ResponseStreamEvent

from agents import Agent, RunConfig, Runner
from agents.memory import SQLiteSession
from agents.stream_events import (
    AgentUpdatedStreamEvent,
    RawResponsesStreamEvent,
    RunItemStreamEvent,
    StreamEvent,
)

from .codex_auth import ensure_openai_credentials
from .codex_mcp import get_codex_mcp_server

API_KEY_READY = ensure_openai_credentials()


@dataclass
class _TaskState:
    queue: asyncio.Queue[dict[str, Any]]
    worker: asyncio.Task[None]


class CodexMCPClient:
    """Codex client backed by the Codex MCP server + OpenAI Agents SDK."""

    def __init__(self) -> None:
        self._tasks: dict[str, _TaskState] = {}
        sessions_dir = Path(os.getenv("CODEX_MCP_SESSION_DIR", "var/codex_sessions"))
        sessions_dir.mkdir(parents=True, exist_ok=True)
        self._sessions_dir = sessions_dir
        self._model = os.getenv("AGENTS_DEFAULT_MODEL", "gpt-4.1-mini")

    async def start_task(self, command: str, room: str, path: str | None = None) -> str:
        task_id = uuid.uuid4().hex
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()

        if not API_KEY_READY:
            await queue.put(
                {
                    "type": "error",
                    "text": (
                        "Codex MCP mode requires an OpenAI API key. "
                        "Run `codex auth login --api-key sk-...` so the key is stored "
                        "in ~/.codex/auth.json, or set OPENAI_API_KEY before starting "
                        "the app."
                    ),
                }
            )
            await queue.put({"type": "done"})
            await queue.put({"type": "__end__"})
            self._tasks[task_id] = _TaskState(
                queue, asyncio.create_task(asyncio.sleep(0))
            )
            return task_id

        agent = await self._build_agent(room, path)
        session = self._session_for_room(room)
        run_config = RunConfig(model=self._model)

        try:
            result = Runner.run_streamed(
                agent,
                input=command,
                context={"room": room, "cwd": path},
                run_config=run_config,
                session=session,
            )
        except Exception as exc:  # pragma: no cover - protective
            await queue.put({"type": "error", "text": f"codex mcp: {exc}"})
            await queue.put({"type": "done"})
            await queue.put({"type": "__end__"})
            self._tasks[task_id] = _TaskState(
                queue, asyncio.create_task(asyncio.sleep(0))
            )
            return task_id

        worker = asyncio.create_task(self._stream_events(task_id, result, queue))
        self._tasks[task_id] = _TaskState(queue=queue, worker=worker)
        return task_id

    async def stream_events(self, task_id: str) -> AsyncIterator[dict[str, Any]]:
        state = self._tasks.get(task_id)
        if not state:
            raise RuntimeError(f"unknown codex task {task_id}")
        queue = state.queue
        while True:
            payload = await queue.get()
            if payload.get("type") == "__end__":
                break
            yield payload

    async def _stream_events(
        self, task_id: str, result, queue: asyncio.Queue[dict[str, Any]]
    ):
        try:
            async for event in result.stream_events():
                for payload in self._translate_event(event):
                    await queue.put(payload)
        except Exception as exc:  # pragma: no cover - defensive
            await queue.put({"type": "error", "text": f"codex mcp stream error: {exc}"})
        finally:
            if getattr(result, "trace", None):
                trace = result.trace.export() if result.trace else None
                trace_id = trace.get("id") if trace else None
                if trace_id:
                    await queue.put(
                        {
                            "type": "log",
                            "text": (
                                "codex trace available (openai traces): " f"{trace_id}"
                            ),
                        }
                    )
            await queue.put({"type": "done"})
            await queue.put({"type": "__end__"})
            self._tasks.pop(task_id, None)

    async def aclose(self) -> None:
        for task_id, state in list(self._tasks.items()):
            state.worker.cancel()
            with suppress(asyncio.CancelledError):
                await state.worker
            await state.queue.put({"type": "done"})
            await state.queue.put({"type": "__end__"})
            self._tasks.pop(task_id, None)

    async def _build_agent(self, room: str, path: str | None) -> Agent[dict[str, Any]]:
        workspace = path or "."
        instructions = (
            "You are OpenAI Codex operating inside the developer workspace "
            f"'{workspace}'. Always execute commands relative to this directory, "
            "use MCP tools (codex, codex-reply, files, shell) instead of guessing, "
            "and describe every change before marking the task as complete."
        )
        server_ctx = await get_codex_mcp_server()
        return Agent(
            name=f"codex-{room}",
            instructions=instructions,
            mcp_servers=[server_ctx],
            model=self._model,
        )

    def _session_for_room(self, room: str) -> SQLiteSession:
        db_path = self._sessions_dir / f"{room}.sqlite3"
        return SQLiteSession(session_id=room, db_path=db_path)

    def _translate_event(self, event: StreamEvent) -> Iterable[dict[str, Any]]:
        if isinstance(event, RawResponsesStreamEvent):
            yield from self._translate_raw_response(event.data)
        elif isinstance(event, RunItemStreamEvent):
            yield from self._translate_run_item(event)
        elif isinstance(event, AgentUpdatedStreamEvent):
            name = getattr(event.new_agent, "name", "agent")
            yield {"type": "log", "text": f"codex switched to agent {name}"}
        else:
            yield {"type": "log", "text": f"codex event: {event}"}

    def _translate_raw_response(
        self, data: ResponseStreamEvent
    ) -> Iterable[dict[str, Any]]:
        event_type = getattr(data, "type", "")
        if event_type == "response.output_text.delta":
            text = getattr(data, "delta", "")
            if text:
                yield {"type": "token", "text": text}
        elif event_type == "response.output_text.done":
            text = getattr(data, "text", None)
            if text:
                yield {"type": "agent_message", "text": text}
        elif event_type == "response.completed":
            yield {"type": "log", "text": "codex: run completed"}
        elif event_type == "response.error":
            message = getattr(data, "error", None)
            detail = getattr(message, "message", None)
            yield {"type": "error", "text": detail or "codex error"}
        elif event_type == "response.refusal.delta":
            text = getattr(data, "delta", "")
            if text:
                yield {"type": "log", "text": text}
        elif event_type in {
            "response.reasoning_summary.delta",
            "response.reasoning_text.delta",
        }:
            text = getattr(data, "delta", "")
            if text:
                yield {"type": "reasoning", "text": text}
        else:
            # Best-effort fallback
            maybe_text = getattr(data, "message", None) or getattr(data, "delta", None)
            if maybe_text:
                yield {"type": "log", "text": str(maybe_text)}

    def _translate_run_item(
        self, event: RunItemStreamEvent
    ) -> Iterable[dict[str, Any]]:
        name = event.name
        raw = getattr(event.item, "raw_item", None)
        text_hint = getattr(raw, "content", None) or getattr(raw, "text", None)
        tool_name = getattr(raw, "name", None) or getattr(event.item, "type", name)
        if name == "tool_called":
            yield {
                "type": "tool",
                "phase": "start",
                "name": tool_name,
                "text": f"codex tool start: {tool_name}",
            }
        elif name == "tool_output":
            msg = text_hint or getattr(raw, "output", None) or "tool completed"
            yield {
                "type": "tool",
                "phase": "end",
                "name": tool_name,
                "text": f"codex tool output: {msg}",
            }
        elif name == "reasoning_item_created":
            msg = text_hint or getattr(raw, "content", "")
            if msg:
                yield {"type": "reasoning", "text": msg}
        elif name == "mcp_approval_requested":
            yield {
                "type": "log",
                "text": "codex requested MCP approval; awaiting policy response",
            }
        elif name == "mcp_approval_response":
            yield {"type": "log", "text": "codex MCP approval resolved"}
        else:
            yield {"type": "log", "text": f"codex event: {name}"}
