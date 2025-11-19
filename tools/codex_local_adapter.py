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
from datetime import datetime, timezone
from pathlib import Path
from typing import AsyncIterator, Dict, List, Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse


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
    if not str(p).startswith(str(REPO_ROOT)):
        raise HTTPException(status_code=400, detail="workspace escapes REPO_ROOT")
    p.mkdir(parents=True, exist_ok=True)
    return p


def _build_args(
    message: str,
    thread_id: Optional[str],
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
        args.extend(["-a", approval_policy])
    if profile:
        args.extend(["-p", profile])
    if include_plan_tool:
        args.append("--include-plan-tool")
    if full_auto:
        args.append("--full-auto")
    if danger_bypass:
        args.append("--dangerously-bypass-approvals-and-sandbox")
    if config:
        for kv in config:
            if isinstance(kv, str) and kv:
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
        # Suppress in chat; optional usage data is not shown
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
    args = _build_args(
        message,
        thread_id,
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
    # If workspace is not a Git repo, add the helper flag unless already present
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

    state: Dict = {"thread_id": thread_id, "last_agent": ""}
    if thread_id:
        RUNNING[str(thread_id)] = proc

    async def consume_stderr():
        assert proc.stderr
        async for line in proc.stderr:
            text = line.decode().rstrip()
            if text:
                yield json.dumps({"type": "error", "text": text}).encode() + b"\n"

    async def generate():
        assert proc.stdout
        # Stream stdout JSONL
        async for raw in proc.stdout:
            line = raw.decode().rstrip("\n")
            if not line:
                continue
            print("[codex-local json]", line)
            evt = _event_from_json_line(line)
            mapped = _map_event(evt or {}, state) if evt else None
            if mapped:
                _log_adapter({"stage": "event", "event": mapped})
                payload = "data: " + json.dumps(mapped, separators=(",", ":")) + "\n\n"
                yield payload.encode()
                if mapped.get("type") == "thread":
                    tid = mapped.get("threadId")
                    if tid:
                        state["thread_id"] = tid
                        RUNNING[str(tid)] = proc
            else:
                if DEBUG_RAW:
                    payload = {"type": "log", "text": line}
                    yield (
                        "data: " + json.dumps(payload, separators=(",", ":")) + "\n\n"
                    ).encode()
                else:
                    print("[codex-local raw]", line)

        # Drain stderr at end (best-effort)
        assert proc.stderr
        async for raw in proc.stderr:
            text = raw.decode().rstrip()
            if not text:
                continue
            if "--json" in text and "deprecated" in text:
                print("[codex-local]", text)
                continue
            payload = {"type": "error", "text": text}
            yield (
                "data: " + json.dumps(payload, separators=(",", ":")) + "\n\n"
            ).encode()

        code = await proc.wait()
        tid = state.get("thread_id")
        if tid and RUNNING.get(str(tid)) is proc:
            RUNNING.pop(str(tid), None)
        payload = {
            "type": "done",
            "threadId": state.get("thread_id"),
            "exitCode": code,
        }
        yield ("data: " + json.dumps(payload, separators=(",", ":")) + "\n\n").encode()

    async for chunk in generate():
        yield chunk


@app.get("/health")
async def health():
    return {"status": "ok", "cwd": str(REPO_ROOT), "version": "codex-local"}


@app.get("/codex/version")
async def codex_version():
    return {"version": "codex-local"}


@app.post("/codex-local/stream")
async def codex_local_stream(body: Dict):
    message = (body or {}).get("message")
    if not message or not isinstance(message, str):
        raise HTTPException(status_code=422, detail="message required")
    workspace = _sanitize_workspace((body or {}).get("workspace"))
    thread_id = (body or {}).get("threadId") or None
    model = (body or {}).get("model") or None
    approval = (body or {}).get("approvalPolicy") or None
    sandbox = (body or {}).get("sandboxMode") or None
    profile = (body or {}).get("profile") or None
    include_plan_tool = (
        bool((body or {}).get("includePlanTool"))
        if "includePlanTool" in (body or {})
        else None
    )
    full_auto = (
        bool((body or {}).get("fullAuto")) if "fullAuto" in (body or {}) else None
    )
    danger_bypass = (
        bool((body or {}).get("dangerBypass"))
        if "dangerBypass" in (body or {})
        else None
    )
    config = (body or {}).get("config") or None
    if config is not None and not isinstance(config, list):
        raise HTTPException(status_code=422, detail="config must be a list of k=v")
    images = (body or {}).get("images") or None
    if images is not None:
        if not isinstance(images, list) or not all(isinstance(x, str) for x in images):
            raise HTTPException(
                status_code=422, detail="images must be a list of paths"
            )
    return StreamingResponse(
        _run_codex(
            message,
            workspace,
            thread_id,
            model=model,
            approval_policy=approval,
            sandbox_mode=sandbox,
            profile=profile,
            include_plan_tool=include_plan_tool,
            full_auto=full_auto,
            danger_bypass=danger_bypass,
            config=config,
            images=images,
        ),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
    )


@app.post("/codex-local/run")
async def codex_local_run(body: Dict):
    message = (body or {}).get("message")
    if not message or not isinstance(message, str):
        raise HTTPException(status_code=422, detail="message required")
    workspace = _sanitize_workspace((body or {}).get("workspace"))
    thread_id = (body or {}).get("threadId") or None
    model = (body or {}).get("model") or None
    approval = (body or {}).get("approvalPolicy") or None
    sandbox = (body or {}).get("sandboxMode") or None
    profile = (body or {}).get("profile") or None
    include_plan_tool = (
        bool((body or {}).get("includePlanTool"))
        if "includePlanTool" in (body or {})
        else None
    )
    full_auto = (
        bool((body or {}).get("fullAuto")) if "fullAuto" in (body or {}) else None
    )
    danger_bypass = (
        bool((body or {}).get("dangerBypass"))
        if "dangerBypass" in (body or {})
        else None
    )
    config = (body or {}).get("config") or None
    if config is not None and not isinstance(config, list):
        raise HTTPException(status_code=422, detail="config must be a list of k=v")
    images = (body or {}).get("images") or None
    if images is not None:
        if not isinstance(images, list) or not all(isinstance(x, str) for x in images):
            raise HTTPException(
                status_code=422, detail="images must be a list of paths"
            )

    args = _build_args(
        message,
        thread_id,
        model=model,
        approval_policy=approval,
        sandbox_mode=sandbox,
        profile=profile,
        include_plan_tool=include_plan_tool,
        full_auto=full_auto,
        danger_bypass=danger_bypass,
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
    if not thread_id or not isinstance(thread_id, str):
        raise HTTPException(status_code=422, detail="threadId required")
    proc = RUNNING.get(thread_id)
    if not proc:
        return {"cancelled": False, "reason": "not found"}
    try:
        proc.terminate()
        await asyncio.wait_for(proc.wait(), timeout=1)
        RUNNING.pop(thread_id, None)
        return {"cancelled": True}
    except Exception:
        with contextlib.suppress(Exception):
            proc.kill()
        RUNNING.pop(thread_id, None)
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
