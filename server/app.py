from __future__ import annotations

import asyncio
import json
import os
from datetime import datetime
from pathlib import Path
from typing import AsyncIterator

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, StreamingResponse
from starlette.routing import Route

from .broker import broadcast
from .providers import default_provider

TRANSCRIPTS_DIR = Path("agents/transcripts")
TRANSCRIPTS_DIR.mkdir(parents=True, exist_ok=True)


async def health(request: Request) -> JSONResponse:
    return JSONResponse({"status": "ok", "ts": datetime.utcnow().isoformat()})


async def chat_send(request: Request) -> JSONResponse:
    room = request.path_params.get("room", "default")
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse({"error": "invalid json"}, status_code=400)

    message = (payload or {}).get("message")
    role = (payload or {}).get("role", "user")
    if not message:
        return JSONResponse({"error": "message required"}, status_code=422)

    rec = {
        "ts": datetime.utcnow().isoformat(),
        "room": room,
        "role": role,
        "message": message,
    }
    _append_transcript(room, rec)
    # Kick off background generation using default provider -> broker
    provider = default_provider()

    async def _run():
        async for tok in provider.stream(message):
            await broadcast.publish(room, {"type": "token", "text": tok})
        await broadcast.publish(room, {"type": "done"})

    asyncio.create_task(_run())
    # Return immediately; events will stream to listeners
    return JSONResponse({"queued": True, "room": room})


async def sse_events(request: Request) -> StreamingResponse:
    room = request.path_params.get("room", "default")
    once = request.query_params.get("once") == "1"

    async def event_gen() -> AsyncIterator[bytes]:
        # Initial hello event
        yield _sse_data({"type": "hello", "room": room}).encode()
        # Then stream room events
        try:
            async for evt in broadcast.stream(room):
                yield _sse_data(evt).encode()
                if once:
                    return
        except asyncio.CancelledError:
            return

    headers = {
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
    }
    return StreamingResponse(
        event_gen(), media_type="text/event-stream", headers=headers
    )


def _sse_data(obj: dict) -> str:
    return "data: " + json.dumps(obj, separators=(",", ":")) + "\n\n"


def _append_transcript(room: str, record: dict) -> None:
    path = TRANSCRIPTS_DIR / f"{room}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


routes = [
    Route("/health", health, methods=["GET"]),
    Route("/chat/{room}", chat_send, methods=["POST"]),
    Route("/events/{room}", sse_events, methods=["GET"]),
]

app = Starlette(debug=os.getenv("DEBUG", "0") == "1", routes=routes)
