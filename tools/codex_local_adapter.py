"""FastAPI adapter that wraps `codex exec --json` for device-auth single-user flow.

Endpoints
---------
POST /codex-local/stream
    Body: {"message": str, "workspace": optional str, "threadId": optional str}
    Streams SSE events translated from codex JSON lines.

POST /codex-local/run
    Same body; returns final agent_message text and threadId (non-stream).

Notes
-----
- Intended for local, single-user device auth. Respects CODEX_HOME/AUTH env.
- Adds CODEX_FLAGS and CODEX_BIN if provided.
- If the target workspace is non-git, you may need CODEX_FLAGS to include
  `--skip-git-repo-check`.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import os
import re
import subprocess
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import AsyncIterator, Dict, List, Optional

from env_loader import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

load_dotenv()


class StreamRequest(BaseModel):
    message: str
    workspace: Optional[str] = None
    threadId: Optional[str] = None
    requestId: Optional[str] = None
    model: Optional[str] = None
    approvalPolicy: Optional[str] = None
    sandboxMode: Optional[str] = None
    profile: Optional[str] = None
    includePlanTool: Optional[bool] = None
    fullAuto: Optional[bool] = None
    dangerBypass: Optional[bool] = None
    config: Optional[str | List[str]] = None
    configList: Optional[List[str]] = None
    images: Optional[List[str]] = None


def _bool_env(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "on", "yes"}


PORT = int(os.getenv("CODEX_LOCAL_PORT", "8790"))
REPO_ROOT = Path(os.getenv("REPO_ROOT", os.getcwd())).resolve()
DEFAULT_WORKSPACE = Path(os.getenv("CODEX_LOCAL_WORKSPACE", REPO_ROOT)).resolve()
CODEX_BIN = (os.getenv("CODEX_BIN") or "codex").strip() or "codex"
CODEX_FLAGS = (os.getenv("CODEX_FLAGS") or "").strip()
DEBUG_RAW = _bool_env("CODEX_LOCAL_DEBUG_RAW", False)
ADAPTER_LOG = os.getenv("CODEX_LOCAL_LOG_FILE") or None
_CODEX_VERSION: Optional[tuple[int, int, int]] = None


def _detect_codex_version() -> Optional[tuple[int, int, int]]:
    raw = None
    try:
        res = subprocess.run(
            [CODEX_BIN, "--version"],
            check=False,
            capture_output=True,
            text=True,
        )
        raw = (res.stdout or res.stderr or "").strip()
        m = re.search(r"(\\d+)\\.(\\d+)\\.(\\d+)", raw)
        if m:
            return tuple(int(m.group(i)) for i in range(1, 4))
    except Exception:
        return None
    return None


_CODEX_VERSION = _detect_codex_version()
# include-plan-tool flag landed after 0.60; older CLIs reject it and exit early.
_INCLUDE_PLAN_SUPPORTED = bool(_CODEX_VERSION and _CODEX_VERSION >= (0, 61, 0))
_STDERR_LEVEL_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d+Z\s+(?P<level>[A-Z]+)\s"
)


def _is_rmcp_noise(text: str) -> bool:
    low = text.lower()
    return "rmcp::" in low or "codex_rmcp_client" in low


def _normalize_include_plan(raw: Optional[bool]) -> Optional[bool]:
    """Clamp include-plan requests to False when the CLI lacks support."""

    if raw is None:
        return None
    if _INCLUDE_PLAN_SUPPORTED:
        return bool(raw)
    ver = ".".join(str(x) for x in _CODEX_VERSION) if _CODEX_VERSION else "unknown"
    _log_adapter(
        {
            "stage": "plan_disabled",
            "reason": "plan tool not supported",
            "codex_version": ver,
        }
    )
    return False


def _adapter_retry_config() -> tuple[int, float, float]:
    try:
        attempts = max(1, int(os.getenv("CODEX_LOCAL_MAX_RETRIES", "3")))
    except Exception:
        attempts = 3
    try:
        base_delay = max(0.1, float(os.getenv("CODEX_LOCAL_RETRY_BASE_DELAY", "1")))
    except Exception:
        base_delay = 1.0
    try:
        max_delay = max(
            base_delay, float(os.getenv("CODEX_LOCAL_RETRY_MAX_DELAY", "8"))
        )
    except Exception:
        max_delay = max(2.0, base_delay)
    return attempts, base_delay, max_delay


_RETRYABLE_LOCAL_ERRORS = (
    "all connection attempts failed",
    "failed to send tool call event",
    "sending into a closed channel",
    "connection refused",
    "connect timed out",
)


def _is_retryable_local_error(text: str | None) -> bool:
    if not text:
        return False
    low = text.strip().lower()
    return any(token in low for token in _RETRYABLE_LOCAL_ERRORS)


def _golden_codex_configs(workspace: Path) -> List[str]:
    """Inline Codex configs matching the GOLDEN format (no config.toml)."""

    ws = str(workspace.resolve())
    repo_root = str(REPO_ROOT)
    python_bin = (os.getenv("PYTHON_BIN") or sys.executable or "python").strip()
    server_path = (REPO_ROOT / "tools" / "task_registry_mcp_server.py").resolve()
    api_base = os.getenv("TASK_REGISTRY_API_BASE", "http://localhost:8800").strip()
    log_default = REPO_ROOT / "var" / "logs" / "task_registry_mcp.log"
    log_path = Path(os.getenv("TASK_REGISTRY_MCP_LOG", str(log_default))).resolve()
    log_path.parent.mkdir(parents=True, exist_ok=True)

    return [
        'model="gpt-5-codex"',
        'model_reasoning_effort="medium"',
        f'projects."{ws}".trust_level="trusted"',
        f'projects."{ws}".network_access=true',
        f'mcp_servers.task_registry.command="{python_bin}"',
        f'mcp_servers.task_registry.args=["{server_path}"]',
        f'mcp_servers.task_registry.cwd="{repo_root}"',
        "mcp_servers.task_registry.startup_timeout_sec=30",
        f'mcp_servers.task_registry.env.TASK_REGISTRY_API_BASE="{api_base}"',
        'mcp_servers.task_registry.env.TASK_REGISTRY_MCP_DEBUG="1"',
        'mcp_servers.task_registry.env.TASK_REGISTRY_MCP_RAW="1"',
        f'mcp_servers.task_registry.env.TASK_REGISTRY_MCP_LOG="{log_path}"',
    ]


app = FastAPI(title="Codex Local Adapter", version="0.1.0")

# Track running codex exec procs by thread id so we can cancel them
RUNNING: Dict[str, asyncio.subprocess.Process] = {}


def _log_adapter(payload: dict) -> None:
    if not ADAPTER_LOG:
        return
    try:
        path = Path(ADAPTER_LOG)
        path.parent.mkdir(parents=True, exist_ok=True)
        rec = {"ts": datetime.now(timezone.utc).isoformat(), **payload}
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _sanitize_workspace(raw: Optional[str]) -> Path:
    if not raw:
        return DEFAULT_WORKSPACE
    p = Path(raw).expanduser()
    if not p.is_absolute():
        p = (REPO_ROOT / p).resolve()
    else:
        p = p.resolve()
    # Allow absolute paths outside REPO_ROOT for local multi-repo workflows;
    # still enforce that the directory exists or can be created.
    try:
        p.mkdir(parents=True, exist_ok=True)
    except Exception:
        raise HTTPException(status_code=400, detail="workspace not writable")
    return p


def _build_args(
    message: str,
    thread_id: Optional[str],
    workspace: Path,
    *,
    model: Optional[str] = None,
    approval_policy: Optional[str] = None,
    sandbox_mode: Optional[str] = None,
    profile: Optional[str] = None,
    include_plan_tool: Optional[bool] = None,
    full_auto: Optional[bool] = None,
    danger_bypass: Optional[bool] = None,
    config: Optional[List[str]] = None,
    images: Optional[List[str]] = None,
) -> list[str]:
    args = ["exec", "--json"]
    if CODEX_FLAGS:
        args.extend(CODEX_FLAGS.split())
    if model:
        args.extend(["-m", model])
    if sandbox_mode:
        args.extend(["-s", sandbox_mode])
    if approval_policy:
        args.extend(["-c", f"approval_policy={approval_policy}"])
    if profile:
        args.extend(["-p", profile])
    if include_plan_tool and _INCLUDE_PLAN_SUPPORTED:
        args.append("--include-plan-tool")
    if full_auto:
        args.append("--full-auto")
    if danger_bypass:
        args.append("--dangerously-bypass-approvals-and-sandbox")

    configs: List[str] = _golden_codex_configs(workspace)
    if config:
        for kv in config:
            if isinstance(kv, str) and kv:
                configs.append(kv)
    for kv in configs:
        args.extend(["-c", kv])

    if images:
        for img in images:
            try:
                p = Path(str(img)).expanduser()
                if not p.is_absolute():
                    p = (REPO_ROOT / p).resolve()
                # Constrain to REPO_ROOT to prevent leaking arbitrary files
                if not str(p).startswith(str(REPO_ROOT)):
                    continue
                args.extend(["-i", str(p)])
            except Exception:
                continue
    if thread_id:
        args.extend(["resume", thread_id, message])
    else:
        args.append(message)
    return args


def _event_from_json_line(line: str) -> Optional[Dict]:
    try:
        return json.loads(line)
    except json.JSONDecodeError:
        return None


def _map_event(evt: Dict, state: Dict) -> Optional[Dict]:
    etype = evt.get("type")
    if etype == "thread.started" and evt.get("thread_id"):
        state["thread_id"] = evt["thread_id"]
        return {"type": "thread", "threadId": evt["thread_id"]}
    if etype == "turn.started":
        return {"type": "log", "text": "turn started"}
    if etype == "turn.completed":
        usage = evt.get("usage")
        if usage:
            return {"type": "usage", "usage": usage}
        return None
    if etype == "turn.failed":
        return {
            "type": "error",
            "text": evt.get("error", {}).get("message", "codex turn failed"),
        }
    if etype in {"item.started", "item.updated", "item.completed"}:
        item = evt.get("item") or {}
        itype = item.get("type")
        if itype == "agent_message" and item.get("text"):
            state["last_agent"] = item["text"]
            return {
                "type": "agent_message",
                "text": item["text"],
                "itemId": item.get("id"),
                "status": item.get("status"),
            }
        if itype == "reasoning" and item.get("text"):
            return {
                "type": "reasoning",
                "text": item["text"],
                "itemId": item.get("id"),
                "status": item.get("status"),
            }
        if itype == "command_execution":
            return {
                "type": "command_execution",
                "command": item.get("command"),
                "output": item.get("aggregated_output", ""),
                "status": item.get("status", "in_progress"),
                "itemId": item.get("id"),
            }
        if itype == "file_change":
            return {
                "type": "file_change",
                "text": item.get("summary") or "file change",
                "status": item.get("status"),
            }
        if itype == "mcp_tool_call":
            label = f"{item.get('server','mcp')}:{item.get('tool','tool')}"
            name = item.get("id") or label
            phase = (
                "start"
                if etype == "item.started"
                else "end"
                if etype == "item.completed"
                else "update"
            )
            result = item.get("result") or {}
            content_blocks = result.get("content") or []
            content_texts = []
            for block in content_blocks:
                if isinstance(block, dict) and block.get("type") == "text":
                    text_val = block.get("text")
                    if isinstance(text_val, str):
                        content_texts.append(text_val)
            stdout = "\n".join(content_texts) if content_texts else None
            error = (item.get("error") or {}).get("message")
            return {
                "type": "tool",
                "name": name,
                "phase": phase,
                "text": label,
                "stdout": stdout,
                "stderr": error,
                "status": item.get("status"),
                "itemId": item.get("id"),
            }
        if itype == "web_search":
            label = f"web search: {item.get('query','')}".strip()
            name = item.get("id") or label or "web_search"
            phase = (
                "start"
                if etype == "item.started"
                else "end"
                if etype == "item.completed"
                else "update"
            )
            return {
                "type": "tool",
                "name": name,
                "phase": phase,
                "text": label or "web search",
                "itemId": item.get("id"),
            }
        if itype == "todo_list":
            items = item.get("items") or []
            phase = (
                "start"
                if etype == "item.started"
                else "end"
                if etype == "item.completed"
                else "update"
            )
            return {
                "type": "plan",
                "items": items,
                "phase": phase,
                "itemId": item.get("id"),
            }
    if etype == "error":
        return {"type": "error", "text": evt.get("message", "codex error")}
    # Handle CLI stream_error payloads tucked under msg
    if (
        "msg" in evt
        and isinstance(evt["msg"], dict)
        and evt["msg"].get("type") == "stream_error"
    ):
        return {
            "type": "error",
            "text": evt["msg"].get("message", "codex stream error"),
        }
    # Broader CLI msg mapping
    msg = evt.get("msg")
    if isinstance(msg, dict):
        mtype = msg.get("type")
        if mtype == "task_started":
            return None
        if mtype == "turn_completed":
            return None
        if mtype == "agent_message" and msg.get("message"):
            state["last_agent"] = msg.get("message", "")
            return {"type": "agent_message", "text": msg.get("message", "")}
        if mtype == "agent_reasoning" and msg.get("text"):
            return {"type": "reasoning", "text": msg.get("text", "")}
        if mtype == "agent_reasoning_section_break":
            return {"type": "reasoning", "text": "---"}
        if mtype == "session.created" and msg.get("session_id"):
            state["thread_id"] = msg.get("session_id")
            return {"type": "thread", "threadId": msg.get("session_id")}
        if mtype in {"item.started", "item.updated", "item.completed"}:
            item = msg.get("item") or {}
            itype = item.get("item_type") or item.get("type")
            text = item.get("text")
            if itype == "assistant_message" and text:
                state["last_agent"] = text
                return {"type": "agent_message", "text": text}
            if itype == "reasoning" and text:
                return {"type": "reasoning", "text": text}
            if itype == "command_execution":
                return {
                    "type": "command_execution",
                    "command": item.get("command") or "",
                    "output": item.get("aggregated_output", ""),
                    "status": item.get("status", "in_progress"),
                }
        if mtype == "token_count":
            info = msg.get("info") or {}
            if not info:
                return None
            total = (info.get("total_token_usage") or {}).get("total_tokens")
            if total is not None:
                return {"type": "usage", "usage": {"total_tokens": total}}
            return {"type": "usage", "usage": info}
        if mtype == "task_started":
            return {"type": "log", "text": "task started"}
        if mtype == "exec_command_begin":
            return {
                "type": "command_execution",
                "command": " ".join(msg.get("command", [])),
                "status": "in_progress",
            }
        if mtype == "exec_command_output_delta":
            chunk = msg.get("chunk", "")
            out = ""
            try:
                out = base64.b64decode(chunk).decode("utf-8", "replace")
            except Exception:
                out = chunk
            return {
                "type": "command_execution",
                "command": "",
                "output": out,
                "status": "in_progress",
            }
        if mtype == "exec_command_end":
            return {
                "type": "command_execution",
                "command": "",
                "output": msg.get("aggregated_output", ""),
                "status": "completed",
            }
        if mtype == "stream_error":
            return {"type": "error", "text": msg.get("message", "codex error")}
    return None


async def _run_codex(
    message: str,
    workspace: Path,
    thread_id: Optional[str],
    *,
    request_id: Optional[str] = None,
    model: Optional[str] = None,
    approval_policy: Optional[str] = None,
    sandbox_mode: Optional[str] = None,
    profile: Optional[str] = None,
    include_plan_tool: Optional[bool] = None,
    full_auto: Optional[bool] = None,
    danger_bypass: Optional[bool] = None,
    config: Optional[List[str]] = None,
    images: Optional[List[str]] = None,
) -> AsyncIterator[bytes]:
    attempts, base_delay, max_delay = _adapter_retry_config()
    delay = base_delay
    attempt = 0
    req_id = request_id or str(uuid.uuid4())
    while attempt < attempts:
        attempt += 1
        args = _build_args(
            message,
            thread_id,
            workspace,
            model=model,
            approval_policy=approval_policy,
            sandbox_mode=sandbox_mode,
            profile=profile,
            include_plan_tool=include_plan_tool,
            full_auto=full_auto,
            danger_bypass=danger_bypass,
            config=config,
            images=images,
        )
        _log_adapter(
            {
                "stage": "request",
                "workspace": str(workspace),
                "thread_id": thread_id,
                "message": message,
                "args": args,
            }
        )
        try:
            if not (workspace / ".git").exists():
                if (
                    "--skip-git-repo-check" not in args
                    and "--skip-git-repo-check" not in CODEX_FLAGS
                ):
                    args.append("--skip-git-repo-check")
        except Exception:
            pass
        env = os.environ.copy()
        # Ensure Codex child sees the intended home so auth.json resolves.
        if "CODEX_HOME" not in env:
            env["CODEX_HOME"] = str(Path.home() / ".codex")
        env.setdefault("CODEX_AUTH_JSON", str(Path(env["CODEX_HOME"]) / "auth.json"))
        env.setdefault(
            "RUST_LOG",
            "rmcp=trace,codex_rmcp_client=trace,codex_core::mcp_connection_manager=trace",
        )
        # Propagate PYTHONPATH so stdio MCP servers can import our modules.
        env.setdefault("PYTHONPATH", str(REPO_ROOT))
        _log_adapter(
            {
                "stage": "env",
                "workspace": str(workspace),
                "thread_id": thread_id,
                "env": {
                    "CODEX_BIN": CODEX_BIN,
                    "CODEX_HOME": env.get("CODEX_HOME"),
                    "PYTHONPATH": env.get("PYTHONPATH"),
                },
            }
        )
        proc = await asyncio.create_subprocess_exec(
            CODEX_BIN,
            *args,
            cwd=str(workspace),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=env,
        )

        state: Dict = {"thread_id": thread_id, "last_agent": ""}
        RUNNING[str(req_id)] = proc
        if thread_id:
            RUNNING[str(thread_id)] = proc

        produced_any = False
        retry_reason: Optional[str] = None

        async def _iter_lines(stream: asyncio.StreamReader) -> AsyncIterator[bytes]:
            buf = b""
            chunk = await stream.read(8192)
            while chunk:
                buf += chunk
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    yield line
                chunk = await stream.read(8192)
            if buf:
                yield buf

        # stdout
        assert proc.stdout
        async for raw in _iter_lines(proc.stdout):
            try:
                line = raw.decode()
            except Exception:
                line = raw.decode(errors="replace")
            line = line.rstrip("\r\n")
            if not line:
                continue
            print("[codex-local json]", line)
            evt = _event_from_json_line(line)
            mapped = _map_event(evt or {}, state) if evt else None
            if mapped:
                if (
                    mapped.get("type") == "error"
                    and not produced_any
                    and _is_retryable_local_error(str(mapped.get("text")))
                ):
                    retry_reason = str(mapped.get("text")) or "codex connection failed"
                    break
                _log_adapter({"stage": "event", "event": mapped})
                payload = "data: " + json.dumps(mapped, separators=(",", ":")) + "\n\n"
                yield payload.encode()
                if mapped.get("type") == "thread":
                    tid = mapped.get("threadId")
                    if tid:
                        state["thread_id"] = tid
                        RUNNING[str(tid)] = proc
                if mapped.get("type") not in {"log"} or mapped.get("text"):
                    produced_any = True
            else:
                if DEBUG_RAW:
                    payload = {"type": "log", "text": line}
                    yield (
                        "data: " + json.dumps(payload, separators=(",", ":")) + "\n\n"
                    ).encode()
                    produced_any = True
                else:
                    print("[codex-local raw]", line)

        if retry_reason:
            if state.get("thread_id"):
                RUNNING.pop(str(state.get("thread_id")), None)
            RUNNING.pop(str(req_id), None)
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
            await proc.wait()
            if attempt >= attempts:
                err_payload = {
                    "type": "error",
                    "text": retry_reason,
                }
                yield (
                    "data: " + json.dumps(err_payload, separators=(",", ":")) + "\n\n"
                ).encode()
                break
            log_payload = {
                "type": "log",
                "text": (
                    f"{retry_reason}; retrying in {delay:.1f}s "
                    f"({attempt}/{attempts})"
                ),
            }
            yield (
                "data: " + json.dumps(log_payload, separators=(",", ":")) + "\n\n"
            ).encode()
            await asyncio.sleep(delay)
            delay = min(delay * 2, max_delay)
            continue

        # Drain stderr best-effort
        assert proc.stderr
        async for raw in _iter_lines(proc.stderr):
            try:
                text = raw.decode()
            except Exception:
                text = raw.decode(errors="replace")
            text = text.rstrip()
            if not text:
                continue
            if "--json" in text and "deprecated" in text:
                print("[codex-local]", text)
                continue
            if _is_rmcp_noise(text):
                _log_adapter({"stage": "stderr", "subsystem": "rmcp", "text": text})
                continue
            # rmcp/stdio servers log to stderr; downgrade INFO/TRACE to log
            level = None
            m = _STDERR_LEVEL_RE.match(text)
            if m:
                level = m.group("level")
            etype = "error"
            if level in {"TRACE", "DEBUG", "INFO"} or "rmcp::" in text:
                etype = "log"
            payload = {"type": etype, "text": text}
            yield (
                "data: " + json.dumps(payload, separators=(",", ":")) + "\n\n"
            ).encode()

        code = await proc.wait()
        tid = state.get("thread_id")
        if tid:
            RUNNING.pop(str(tid), None)
        RUNNING.pop(str(req_id), None)
        payload = {
            "type": "done",
            "threadId": state.get("thread_id"),
            "exitCode": code,
        }
        yield ("data: " + json.dumps(payload, separators=(",", ":")) + "\n\n").encode()
        break


@app.get("/health")
async def health():
    return {"status": "ok", "cwd": str(REPO_ROOT), "version": "codex-local"}


@app.get("/codex/version")
async def codex_version():
    return {"version": "codex-local"}


@app.get("/codex/info")
async def codex_info():
    """Mirror the minimal shape expected by backend health checks."""

    return {
        "executablePath": str(Path(CODEX_BIN).resolve()),
        "version": "codex-local",
        "cwd": str(REPO_ROOT),
    }


@app.post("/codex-local/stream")
async def codex_local_stream(body: StreamRequest):
    config = body.configList or body.config
    if config is not None and not isinstance(config, list):
        config = [str(config)]
    images = body.images
    if images is not None:
        if not isinstance(images, list) or not all(isinstance(x, str) for x in images):
            raise HTTPException(
                status_code=422, detail="images must be a list of paths"
            )
    include_plan = _normalize_include_plan(body.includePlanTool)
    workspace = _sanitize_workspace(body.workspace)
    return StreamingResponse(
        _run_codex(
            body.message,
            workspace,
            body.threadId,
            request_id=body.requestId,
            model=body.model,
            approval_policy=body.approvalPolicy,
            sandbox_mode=body.sandboxMode,
            profile=body.profile,
            include_plan_tool=include_plan,
            full_auto=body.fullAuto,
            danger_bypass=body.dangerBypass,
            config=config,
            images=images,
        ),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
    )


@app.post("/codex-local/run")
async def codex_local_run(body: StreamRequest):
    config = body.configList or body.config
    if config is not None and not isinstance(config, list):
        config = [str(config)]
    images = body.images
    if images is not None:
        if not isinstance(images, list) or not all(isinstance(x, str) for x in images):
            raise HTTPException(
                status_code=422, detail="images must be a list of paths"
            )

    include_plan = _normalize_include_plan(body.includePlanTool)
    workspace = _sanitize_workspace(body.workspace)
    thread_id = body.threadId
    args = _build_args(
        body.message,
        thread_id,
        workspace,
        model=body.model,
        approval_policy=body.approvalPolicy,
        sandbox_mode=body.sandboxMode,
        profile=body.profile,
        include_plan_tool=include_plan,
        full_auto=body.fullAuto,
        danger_bypass=body.dangerBypass,
        config=config,
        images=images,
    )
    try:
        if not (workspace / ".git").exists():
            if (
                "--skip-git-repo-check" not in args
                and "--skip-git-repo-check" not in CODEX_FLAGS
            ):
                args.append("--skip-git-repo-check")
    except Exception:
        pass
    env = os.environ.copy()
    proc = await asyncio.create_subprocess_exec(
        CODEX_BIN,
        *args,
        cwd=str(workspace),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=env,
    )

    assert proc.stdout
    assert proc.stderr
    final_thread = thread_id
    last_agent = ""
    stderr_lines = []
    async for raw in proc.stdout:
        line = raw.decode().rstrip("\n")
        if not line:
            continue
        evt = _event_from_json_line(line)
        if evt:
            if evt.get("type") == "thread.started" and evt.get("thread_id"):
                final_thread = evt["thread_id"]
            if evt.get("type") == "item.completed":
                item = evt.get("item") or {}
                if item.get("type") == "agent_message" and item.get("text"):
                    last_agent = item["text"]

    async for raw in proc.stderr:
        text = raw.decode().rstrip()
        if text:
            stderr_lines.append(text)

    code = await proc.wait()
    if code != 0:
        raise HTTPException(
            status_code=500, detail="; ".join(stderr_lines) or f"codex exited {code}"
        )

    return {"threadId": final_thread, "result": last_agent}


@app.post("/codex-local/cancel")
async def codex_local_cancel(body: Dict):
    thread_id = (body or {}).get("threadId")
    request_id = (body or {}).get("requestId")
    key = None
    if isinstance(thread_id, str) and thread_id.strip():
        key = thread_id.strip()
    elif isinstance(request_id, str) and request_id.strip():
        key = request_id.strip()
    if not key:
        raise HTTPException(status_code=422, detail="threadId or requestId required")
    proc = RUNNING.get(key)
    if not proc:
        # Idempotent cancel: treat missing as already-stopped.
        return {"cancelled": True, "reason": "not found"}
    try:
        proc.terminate()
        await asyncio.wait_for(proc.wait(), timeout=1)
        RUNNING.pop(key, None)
        return {"cancelled": True}
    except Exception:
        with contextlib.suppress(Exception):
            proc.kill()
        RUNNING.pop(key, None)
        return {"cancelled": False, "reason": "kill sent"}


def main() -> None:
    import uvicorn

    uvicorn.run(
        app,
        host="0.0.0.0",
        port=PORT,
        reload=_bool_env("CODEX_LOCAL_RELOAD", False),
    )


if __name__ == "__main__":
    main()
