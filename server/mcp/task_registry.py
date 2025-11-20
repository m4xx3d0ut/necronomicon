from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from typing import Any, Iterable

import httpx

PROTOCOL_VERSION = "2025-06-18"


def _text_block(text: str) -> dict[str, str]:
    return {"type": "text", "text": text}


class TaskRegistryAPI:
    """Tiny helper that forwards MCP tool calls to our HTTP task endpoints."""

    def __init__(self, base_url: str | None = None, *, timeout: float = 10.0) -> None:
        raw = base_url or os.getenv("TASK_REGISTRY_API_BASE", "http://localhost:8800")
        self.base_url = raw.rstrip("/")
        self._timeout = timeout

    def _post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        resp = httpx.post(url, json=payload, timeout=self._timeout)
        resp.raise_for_status()
        return resp.json()

    def assign_task(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._post("/api/task_registry/pm.assign_task", payload)

    def dev_update(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._post("/api/task_registry/dev.task_update", payload)

    def confirm_task(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._post("/api/task_registry/pm.confirm_task", payload)

    def copy_from_dev(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._post("/api/task_registry/copy_from_dev", payload)

    def health(self) -> dict[str, Any]:
        return self._post("/api/task_registry/mcp.health", {})


@dataclass
class ToolResult:
    content: list[dict[str, str]]
    is_error: bool = False


class TaskRegistryMCPHandler:
    """Builds tool definitions and executes calls via the TaskRegistryAPI."""

    def __init__(self, api: TaskRegistryAPI | None = None) -> None:
        self._api = api or TaskRegistryAPI()

    def tool_definitions(self) -> list[dict[str, Any]]:
        return [
            {
                "name": "pm.assign_task",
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
                "name": "pm.copy_from_dev",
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
                "name": "dev.task_update",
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
                "name": "pm.confirm_task",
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
                "name": "task_registry.health",
                "description": "Simple health check for the task registry MCP server.",
                "inputSchema": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {},
                },
            },
        ]

    def call_tool(self, name: str, arguments: dict[str, Any] | None) -> ToolResult:
        args = arguments or {}
        try:
            if name == "pm.assign_task":
                payload = self._build_assign_payload(args)
                data = self._api.assign_task(payload)
                task = data.get("task", {})
                text = self._format_success(
                    "pm.assign_task",
                    task,
                    extra="Assigned to {}".format(payload["dev_agent_id"]),
                )
                return ToolResult([_text_block(text)])
            if name == "pm.copy_from_dev":
                payload = self._build_copy_payload(args)
                data = self._api.copy_from_dev(payload)
                text = (
                    f"pm.copy_from_dev copied {data.get('copied')} from "
                    f"{payload['source_path']} to {payload['dest_path']}"
                )
                return ToolResult([_text_block(text)])
            if name == "dev.task_update":
                payload = self._build_update_payload(args)
                data = self._api.dev_update(payload)
                summary = payload.get("summary", "update")
                text = self._format_success(
                    "dev.task_update",
                    data.get("task", {}),
                    extra=summary,
                )
                return ToolResult([_text_block(text)])
            if name == "pm.confirm_task":
                payload = self._build_confirm_payload(args)
                data = self._api.confirm_task(payload)
                text = self._format_success(
                    "pm.confirm_task",
                    data.get("task", {}),
                    extra=payload.get("decision", "decision"),
                )
                return ToolResult([_text_block(text)])
            if name == "task_registry.health":
                data = self._api.health()
                status = data.get("status", "unknown")
                return ToolResult([_text_block(f"task_registry.health -> {status}")])
            raise ValueError(f"Unknown tool: {name}")
        except (httpx.RequestError, httpx.HTTPStatusError) as exc:
            message = f"HTTP error calling {name}: {exc}"
            return ToolResult([_text_block(message)], is_error=True)
        except ValueError as exc:
            return ToolResult([_text_block(str(exc))], is_error=True)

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
        payload = {
            "dev_room": str(args["dev_room"]),
            "source_path": str(args["source_path"]),
            "dest_path": str(args["dest_path"]),
        }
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


class MCPStdioServer:
    def __init__(self, handler: TaskRegistryMCPHandler) -> None:
        self._handler = handler
        self._shutdown = False

    def serve(self) -> None:
        while not self._shutdown:
            message = self._read_message()
            if message is None:
                break
            response = self._handle_message(message)
            if response is not None:
                self._write_message(response)
        # Flush stdout on exit
        sys.stdout.flush()

    def _handle_message(self, message: dict[str, Any]) -> dict[str, Any] | None:
        method = message.get("method")
        msg_id = message.get("id")
        try:
            if method == "initialize":
                return self._respond(
                    msg_id,
                    result={
                        "protocolVersion": PROTOCOL_VERSION,
                        "capabilities": {"tools": {"listChanged": False}},
                        "instructions": (
                            "Task registry MCP server exposing pm.assign_task, "
                            "dev.task_update, and pm.confirm_task."
                        ),
                    },
                )
            if method == "tools/list":
                tools = self._handler.tool_definitions()
                return self._respond(msg_id, result={"tools": tools})
            if method == "tools/call":
                params = message.get("params") or {}
                name = params.get("name")
                if not name:
                    raise ValueError("tools/call missing tool name")
                args = params.get("arguments")
                result = self._handler.call_tool(name, args)
                payload = {"content": result.content, "isError": result.is_error}
                return self._respond(msg_id, result=payload)
            if method == "ping":
                return self._respond(msg_id, result={})
            if method == "shutdown":
                self._shutdown = True
                return self._respond(msg_id, result={})
            if method == "notifications/initialized":
                return None
            if method == "notifications/progress":
                return None
            if msg_id is None:
                return None
            return self._respond(
                msg_id,
                error={
                    "code": -32601,
                    "message": f"Method {method} not implemented",
                },
            )
        except Exception as exc:  # pragma: no cover - defensive safeguard
            if msg_id is None:
                return None
            return self._respond(
                msg_id,
                error={"code": -32002, "message": f"Server error: {exc}"},
            )

    def _read_message(self) -> dict[str, Any] | None:
        headers: dict[str, str] = {}
        while True:
            line = sys.stdin.buffer.readline()
            if not line:
                return None
            stripped = line.strip()
            if not stripped:
                break
            if b":" not in stripped:
                continue
            key, value = stripped.split(b":", 1)
            headers[key.decode("ascii", "ignore").lower()] = value.decode(
                "utf-8", "ignore"
            ).strip()
        length_str = headers.get("content-length")
        if not length_str:
            return None
        length = int(length_str)
        body = sys.stdin.buffer.read(length)
        if not body:
            return None
        return json.loads(body.decode("utf-8"))

    def _write_message(self, payload: dict[str, Any]) -> None:
        data = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        header = f"Content-Length: {len(data)}\r\n\r\n".encode("ascii")
        sys.stdout.buffer.write(header)
        sys.stdout.buffer.write(data)
        sys.stdout.buffer.flush()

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
    handler = TaskRegistryMCPHandler()
    server = MCPStdioServer(handler)
    server.serve()
