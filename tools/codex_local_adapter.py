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
import json
import os
from pathlib import Path
from typing import AsyncIterator, Dict, Optional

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

app = FastAPI(title="Codex Local Adapter", version="0.1.0")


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


def _build_args(message: str, thread_id: Optional[str]) -> list[str]:
    args = ["exec", "--json"]
    if CODEX_FLAGS:
        args.extend(CODEX_FLAGS.split())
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
        return {"type": "usage", "usage": evt.get("usage")}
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
    return None


async def _run_codex(
    message: str, workspace: Path, thread_id: Optional[str]
) -> AsyncIterator[bytes]:
    args = _build_args(message, thread_id)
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
            evt = _event_from_json_line(line)
            mapped = _map_event(evt or {}, state) if evt else None
            if mapped:
                payload = "data: " + json.dumps(mapped, separators=(",", ":")) + "\n\n"
                yield payload.encode()
            else:
                # Pass through raw lines for visibility
                payload = {
                    "type": "log",
                    "text": line,
                }
                yield (
                    "data: " + json.dumps(payload, separators=(",", ":")) + "\n\n"
                ).encode()

        # Drain stderr at end (best-effort)
        assert proc.stderr
        async for raw in proc.stderr:
            text = raw.decode().rstrip()
            if not text:
                continue
            payload = {"type": "error", "text": text}
            yield (
                "data: " + json.dumps(payload, separators=(",", ":")) + "\n\n"
            ).encode()

        code = await proc.wait()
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
    return {"status": "ok", "cwd": str(REPO_ROOT)}


@app.post("/codex-local/stream")
async def codex_local_stream(body: Dict):
    message = (body or {}).get("message")
    if not message or not isinstance(message, str):
        raise HTTPException(status_code=422, detail="message required")
    workspace = _sanitize_workspace((body or {}).get("workspace"))
    thread_id = (body or {}).get("threadId") or None
    return StreamingResponse(
        _run_codex(message, workspace, thread_id),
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

    args = _build_args(message, thread_id)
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
