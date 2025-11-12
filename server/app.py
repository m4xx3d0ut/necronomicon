from __future__ import annotations

import asyncio
import json
import os
from datetime import datetime
from pathlib import Path
from typing import AsyncIterator

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, StreamingResponse
from starlette.routing import Route
from starlette.staticfiles import StaticFiles
from starlette.templating import Jinja2Templates

from .broker import broadcast
from .codex_client import get_codex_client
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

    await _enqueue_message(room, message, role)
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


async def _enqueue_message(room: str, message: str, role: str = "user") -> None:
    rec = {
        "ts": datetime.utcnow().isoformat(),
        "room": room,
        "role": role,
        "message": message,
    }
    _append_transcript(room, rec)

    if message.strip().startswith("/"):
        client = get_codex_client()

        async def _run_codex() -> None:
            try:
                task_id = await client.start_task(message, room)
                async for evt in client.stream_events(task_id):
                    if evt.get("type") in {"token", "done", "error", "log"}:
                        await broadcast.publish(room, evt)
                    else:
                        await broadcast.publish(room, {"type": "log", "data": evt})
            except Exception as e:  # pragma: no cover
                await broadcast.publish(room, {"type": "error", "text": str(e)})

        asyncio.create_task(_run_codex())
    else:
        provider = default_provider()

        async def _run_echo() -> None:
            async for tok in provider.stream(message):
                await broadcast.publish(room, {"type": "token", "text": tok})
            await broadcast.publish(room, {"type": "done"})

        asyncio.create_task(_run_echo())


routes = [
    Route("/health", health, methods=["GET"]),
    Route("/chat/{room}", chat_send, methods=["POST"]),
    Route("/events/{room}", sse_events, methods=["GET"]),
]

app = Starlette(debug=os.getenv("DEBUG", "0") == "1", routes=routes)
if Path("web/mockups").exists():
    app.mount(
        "/ui/mockups", StaticFiles(directory="web/mockups", html=True), name="mockups"
    )
if Path("web/static").exists():
    app.mount("/static", StaticFiles(directory="web/static"), name="static")

TEMPLATES = Jinja2Templates(directory="web/templates")


async def ui_index(request: Request) -> HTMLResponse:
    return TEMPLATES.TemplateResponse(request, "index.html", {"rooms": ["pm", "dev"]})


async def ui_send(request: Request) -> HTMLResponse:
    room = request.path_params.get("room", "default")
    form = await request.form()
    message = str(form.get("message", "")).strip()
    if not message:
        return HTMLResponse("", status_code=204)
    await _enqueue_message(room, message, role="you")
    return TEMPLATES.TemplateResponse(
        request, "_message.html", {"room": room, "role": "you", "text": message}
    )


app.add_route("/", ui_index, methods=["GET"])
app.add_route("/ui/send/{room}", ui_send, methods=["POST"])
