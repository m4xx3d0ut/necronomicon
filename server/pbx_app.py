from __future__ import annotations

import asyncio
import base64
from datetime import datetime, timezone
import json
import logging
import os
import sys
from pathlib import Path
from typing import Any, Mapping

from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse
from starlette.responses import Response, StreamingResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles
from starlette.templating import Jinja2Templates

from .pbx_client import PBXActionResult, PBXClientProtocol, PBXHTTPClient
from .pbx_delivery import (
    DeliveryService,
    DeliveryTarget,
    resolve_delivery,
    target_for_agent,
)
from .pbx_tmux import TmuxControlService
from .security import BasicAuthMiddleware, RateLimitMiddleware


logger = logging.getLogger("necronomicon.pbx")

DEFERRED_PBX_PANELS: dict[str, str] = {
    "star_dismiss_mutation": (
        "Agent list exposes starred/dismissed state when PBX returns it, but this"
        " web slice does not mutate those fields until PBX exposes a stable API."
    ),
    "merge_issue_close": (
        "PR and issue panels fetch read-only context; merge/comment/close remain"
        " TUI or future PBX API actions."
    ),
    "slash_command_catalog": (
        "Custom slash commands need a PBX/TUI catalog endpoint before the web UI"
        " can render the same shortcuts beyond free-form follow-up delivery."
    ),
    "joplin_advanced_note_flows": (
        "The web UI exposes Joplin status and document creation. Browse, edit,"
        " log, copy, and sync flows remain deferred to a focused web UX pass."
    ),
    "pr_issue_mutations": (
        "PR/issue prompt helpers are available, but merge, comment, close, and"
        " clear remain deferred to TUI or future PBX API safety policy."
    ),
    "events_stream_proxy": (
        "/events/pbx currently performs browser snapshot polling only. A future"
        " pass should proxy or subscribe to PBX /v1/events/stream when the daemon"
        " exposes a browser-safe event contract."
    ),
}


def _asset_root() -> Path:
    env_root = os.getenv("NECRONOMICON_ASSET_ROOT", "").strip()
    candidates: list[Path] = []
    if env_root:
        candidates.append(Path(env_root).expanduser())
    candidates.extend(
        [
            Path(__file__).resolve().parent.parent,
            Path(sys.prefix) / "share" / "necronomicon",
        ]
    )
    for candidate in candidates:
        if (candidate / "web" / "templates").is_dir():
            return candidate
    return candidates[0]


ASSET_ROOT = _asset_root()
TEMPLATES = Jinja2Templates(directory=str(ASSET_ROOT / "web" / "templates"))


def _time_hm(value: str) -> str:
    return (value or "")[:16].replace("T", " ")


def _epoch_hm(value: Any) -> str:
    try:
        ts = float(value)
    except Exception:
        return ""
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M")


TEMPLATES.env.filters["time_hm"] = _time_hm
TEMPLATES.env.filters["epoch_hm"] = _epoch_hm


def _state(request: Request) -> dict[str, Any]:
    return request.app.state.pbx_state


async def _snapshot(request: Request) -> dict[str, Any]:
    return await _state(request)["client"].snapshot()


def _first_agent(snapshot: Mapping[str, Any]) -> Mapping[str, Any] | None:
    agents = snapshot.get("agents")
    if isinstance(agents, list) and agents:
        first = agents[0]
        return first if isinstance(first, Mapping) else None
    return None


def _find_agent(
    snapshot: Mapping[str, Any], agent_id: str
) -> Mapping[str, Any] | None:
    for agent in snapshot.get("agents") or []:
        if not isinstance(agent, Mapping):
            continue
        if str(agent.get("agent_id") or agent.get("id") or "") == agent_id:
            return agent
    return None


def _safe_int(raw: Any) -> int | None:
    try:
        return int(str(raw).strip())
    except Exception:
        return None


def _result_context(result: PBXActionResult) -> dict[str, Any]:
    return {
        "ok": result.ok,
        "channel": result.channel,
        "summary": result.summary,
        "detail": result.detail,
        "data": result.data or {},
    }


def _tmux_refresh_seconds() -> int:
    try:
        return max(2, int(float(os.getenv("PBX_TMUX_REFRESH_SECONDS", "4"))))
    except ValueError:
        return 4


def _with_tmux_metadata(request: Request, target: DeliveryTarget) -> DeliveryTarget:
    tmux: TmuxControlService = _state(request)["tmux"]
    metadata = {**target.metadata, **tmux.delivery_metadata(target.agent_id)}
    return DeliveryTarget(
        agent_id=target.agent_id,
        metadata=metadata,
        fork=target.fork,
    )


def _safe_delivery_message(form_value: Any) -> tuple[str, bool]:
    message = str(form_value or "")
    return message, bool(message.strip())


def _tmux_context(
    request: Request,
    agent: Mapping[str, Any] | None,
    forks: list[Mapping[str, Any]],
) -> dict[str, Any]:
    tmux: TmuxControlService = _state(request)["tmux"]
    status = tmux.pane_status(agent, forks)
    if agent:
        target = _with_tmux_metadata(request, target_for_agent(agent, forks))
        decision = resolve_delivery(target, "auto")
        status = {**status, "delivery": decision.__dict__}
    return status


async def health(request: Request) -> JSONResponse:
    client: PBXClientProtocol = _state(request)["client"]
    return JSONResponse(
        {
            "status": "ok",
            "app": "necronomicon-pbx",
            "pbx": client.browser_safe_config(),
            "deferred": DEFERRED_PBX_PANELS,
            "tmux": {
                "refresh_seconds": _tmux_refresh_seconds(),
                "capture_lines": os.getenv("PBX_TMUX_CAPTURE_LINES", "200"),
            },
        }
    )


async def index(request: Request) -> HTMLResponse:
    snap = await _snapshot(request)
    return TEMPLATES.TemplateResponse(
        request,
        "pbx/index.html",
        {
            "snapshot": snap,
            "agents": snap.get("agents") or [],
            "campaigns": snap.get("campaigns") or [],
            "forks": snap.get("forks") or [],
            "joplin": snap.get("joplin") or {},
            "health": snap.get("health") or {},
            "deferred": DEFERRED_PBX_PANELS,
            "tmux_refresh_seconds": _tmux_refresh_seconds(),
            "delivery_records": _state(request)["delivery"].audit_log.recent(),
        },
    )


async def events_pbx(request: Request) -> StreamingResponse:
    # Derived UI refresh only. This route deliberately does not poll as callers
    # and does not claim queued command pickup; caller polling remains explicit
    # nohup behavior owned by Agent PBX sessions.
    interval = max(5.0, float(os.getenv("PBX_UI_REFRESH_SECONDS", "12")))

    async def event_source():
        while True:
            if await request.is_disconnected():
                break
            try:
                snap = await _snapshot(request)
                payload = {
                    "type": "snapshot",
                    "agents": len(snap.get("agents") or []),
                    "campaigns": len(snap.get("campaigns") or []),
                    "forks": len(snap.get("forks") or []),
                    "health": (snap.get("health") or {}).get("status"),
                }
            except Exception as exc:
                payload = {"type": "error", "detail": str(exc)}
            yield f"data: {json.dumps(payload, ensure_ascii=False)}\n\n".encode()
            await asyncio.sleep(interval)

    return StreamingResponse(event_source(), media_type="text/event-stream")


async def ui_agents(request: Request) -> HTMLResponse:
    snap = await _snapshot(request)
    return TEMPLATES.TemplateResponse(
        request,
        "pbx/partials/agents.html",
        {
            "agents": snap.get("agents") or [],
            "forks": snap.get("forks") or [],
        },
    )


async def ui_thread(request: Request) -> HTMLResponse:
    snap = await _snapshot(request)
    agent_id = request.path_params.get("agent_id") or ""
    if not agent_id:
        first = _first_agent(snap)
        agent_id = str(first.get("agent_id") if first else "")
    agent = _find_agent(snap, agent_id) if agent_id else _first_agent(snap)
    thread: dict[str, Any]
    if agent:
        resolved_id = str(agent.get("agent_id") or agent.get("id") or "")
        try:
            thread = await _state(request)["client"].get_thread(resolved_id)
        except Exception as exc:
            thread = {"agent_id": resolved_id, "events": [], "error": str(exc)}
    else:
        thread = {"agent_id": "", "events": []}
    return TEMPLATES.TemplateResponse(
        request,
        "pbx/partials/thread.html",
        {
            "agent": agent,
            "thread": thread,
            "forks": snap.get("forks") or [],
            "tmux_refresh_seconds": _tmux_refresh_seconds(),
        },
    )


async def ui_campaigns(request: Request) -> HTMLResponse:
    snap = await _snapshot(request)
    return TEMPLATES.TemplateResponse(
        request,
        "pbx/partials/campaigns.html",
        {
            "campaigns": snap.get("campaigns") or [],
            "agents": snap.get("agents") or [],
        },
    )


async def ui_forks(request: Request) -> HTMLResponse:
    snap = await _snapshot(request)
    return TEMPLATES.TemplateResponse(
        request,
        "pbx/partials/forks.html",
        {"forks": snap.get("forks") or []},
    )


async def ui_queue(request: Request) -> HTMLResponse:
    snap = await _snapshot(request)
    return TEMPLATES.TemplateResponse(
        request,
        "pbx/partials/queue.html",
        {"agents": snap.get("agents") or []},
    )


async def ui_joplin(request: Request) -> HTMLResponse:
    snap = await _snapshot(request)
    return TEMPLATES.TemplateResponse(
        request,
        "pbx/partials/joplin.html",
        {"joplin": snap.get("joplin") or {}},
    )


async def ui_health(request: Request) -> HTMLResponse:
    snap = await _snapshot(request)
    return TEMPLATES.TemplateResponse(
        request,
        "pbx/partials/health.html",
        {
            "health": snap.get("health") or {},
            "deferred": DEFERRED_PBX_PANELS,
        },
    )


async def ui_delivery_audit(request: Request) -> HTMLResponse:
    delivery: DeliveryService = _state(request)["delivery"]
    return TEMPLATES.TemplateResponse(
        request,
        "pbx/partials/delivery_audit.html",
        {"records": delivery.audit_log.recent()},
    )


async def ui_pr_issue(request: Request) -> HTMLResponse:
    snap = await _snapshot(request)
    return TEMPLATES.TemplateResponse(
        request,
        "pbx/partials/pr_issue.html",
        {
            "agents": snap.get("agents") or [],
            "pr_context": None,
            "issue_context": None,
            "error": None,
            "selected_agent_id": "",
            "selected_kind": "pr",
            "selected_number": None,
        },
    )


async def ui_send(request: Request) -> HTMLResponse:
    snap = await _snapshot(request)
    agent_id = request.path_params.get("agent_id", "")
    agent = _find_agent(snap, agent_id)
    form = await request.form()
    message, has_message = _safe_delivery_message(form.get("message"))
    delivery = str(form.get("delivery") or "auto")
    if not agent or not has_message:
        result = PBXActionResult(
            ok=False,
            channel="none",
            summary="Agent and message are required",
        )
    else:
        target = _with_tmux_metadata(
            request,
            target_for_agent(agent, snap.get("forks") or []),
        )
        service: DeliveryService = _state(request)["delivery"]
        logger.info(
            "pbx_delivery_request",
            extra={
                "agent_id": target.agent_id,
                "requested": delivery,
                "tmux_pane_id": target.tmux_pane_id,
                "pbx_mode": target.pbx_mode,
            },
        )
        result = await service.deliver(
            target=target,
            message=message,
            requested=delivery,
        )
    return TEMPLATES.TemplateResponse(
        request,
        "pbx/partials/delivery_result.html",
        {"result": _result_context(result)},
    )


async def ui_plan_select(request: Request) -> HTMLResponse:
    snap = await _snapshot(request)
    agent_id = request.path_params.get("agent_id", "")
    agent = _find_agent(snap, agent_id)
    form = await request.form()
    option = str(form.get("option") or "").strip()
    notes = str(form.get("notes") or "").strip()
    delivery = str(form.get("delivery") or "auto")
    msg = f"Selected plan option: {option}"
    if notes:
        msg = f"{msg}\nOperator notes: {notes}"
    if not agent or not option:
        result = PBXActionResult(False, "none", "Agent and option are required")
    else:
        target = _with_tmux_metadata(
            request,
            target_for_agent(agent, snap.get("forks") or []),
        )
        service: DeliveryService = _state(request)["delivery"]
        result = await service.deliver(
            target=target,
            message=msg,
            requested=delivery,
        )
    return TEMPLATES.TemplateResponse(
        request,
        "pbx/partials/delivery_result.html",
        {"result": _result_context(result)},
    )


async def ui_context_prompt(request: Request) -> HTMLResponse:
    snap = await _snapshot(request)
    agent_id = request.path_params.get("agent_id", "")
    agent = _find_agent(snap, agent_id)
    form = await request.form()
    kind = str(form.get("kind") or "pr")
    number = str(form.get("number") or "").strip()
    title = str(form.get("title") or "").strip()
    delivery = str(form.get("delivery") or "auto")
    if not agent or not number:
        result = PBXActionResult(False, "none", "Agent and number are required")
    else:
        label = "issue" if kind == "issue" else "pull request"
        action = "mitigation" if kind == "issue" else "review"
        message = (
            f"Please prepare a {action} for {label} #{number}."
            f"\nContext title: {title or 'not provided'}"
            "\nUse the Agent PBX PR/issue context already available to you."
        )
        target = _with_tmux_metadata(
            request,
            target_for_agent(agent, snap.get("forks") or []),
        )
        service: DeliveryService = _state(request)["delivery"]
        result = await service.deliver(
            target=target,
            message=message,
            requested=delivery,
        )
    return TEMPLATES.TemplateResponse(
        request,
        "pbx/partials/delivery_result.html",
        {"result": _result_context(result)},
    )


async def ui_tmux_panel(request: Request) -> HTMLResponse:
    snap = await _snapshot(request)
    agent_id = request.path_params.get("agent_id", "")
    agent = _find_agent(snap, agent_id)
    status = _tmux_context(request, agent, snap.get("forks") or [])
    return TEMPLATES.TemplateResponse(
        request,
        "pbx/partials/tmux.html",
        {
            "agent": agent,
            "agent_id": agent_id,
            "tmux": status,
            "tmux_refresh_seconds": _tmux_refresh_seconds(),
        },
    )


async def ui_tmux_config(request: Request) -> HTMLResponse:
    snap = await _snapshot(request)
    agent_id = request.path_params.get("agent_id", "")
    agent = _find_agent(snap, agent_id)
    form = await request.form()
    tmux: TmuxControlService = _state(request)["tmux"]
    try:
        action = str(form.get("action") or "auto")
        if action == "select":
            tmux.set_manual_pane(agent_id, str(form.get("pane_id") or ""))
        elif action == "detach":
            tmux.detach(agent_id)
        elif action == "disable":
            tmux.set_direct_enabled(agent_id, False)
        elif action == "enable":
            tmux.set_direct_enabled(agent_id, True)
        else:
            tmux.use_auto_match(agent_id)
        error = None
    except Exception as exc:  # noqa: BLE001 - surface invalid pane selections.
        error = str(exc)
    status = _tmux_context(request, agent, snap.get("forks") or [])
    if error:
        status = {**status, "action_error": error}
    return TEMPLATES.TemplateResponse(
        request,
        "pbx/partials/tmux.html",
        {
            "agent": agent,
            "agent_id": agent_id,
            "tmux": status,
            "tmux_refresh_seconds": _tmux_refresh_seconds(),
        },
    )


async def ui_tmux_key(request: Request) -> HTMLResponse:
    snap = await _snapshot(request)
    agent_id = request.path_params.get("agent_id", "")
    agent = _find_agent(snap, agent_id)
    form = await request.form()
    tmux: TmuxControlService = _state(request)["tmux"]
    status = _tmux_context(request, agent, snap.get("forks") or [])
    selected = status.get("selected_pane") or {}
    pane_id = str(selected.get("pane_id") or "")
    try:
        if not status.get("available") or not pane_id:
            raise ValueError(status.get("reason") or "tmux pane unavailable")
        key = tmux.send_direct_key(pane_id, str(form.get("key") or ""))
        result = PBXActionResult(
            True,
            "tmux",
            f"Sent {key} to tmux pane {pane_id}",
            data={"tmux": {"pane_id": pane_id, "key": key}},
        )
    except Exception as exc:  # noqa: BLE001 - render safe key helper result.
        result = PBXActionResult(False, "tmux", "Tmux key helper failed", str(exc))
    return TEMPLATES.TemplateResponse(
        request,
        "pbx/partials/delivery_result.html",
        {"result": _result_context(result)},
    )


async def ui_campaign_followup(request: Request) -> HTMLResponse:
    form = await request.form()
    client: PBXClientProtocol = _state(request)["client"]
    try:
        result = await client.send_campaign_followup(
            campaign_id=request.path_params["campaign_id"],
            assignment_id=request.path_params.get("assignment_id"),
            target_agent_id=str(form.get("target_agent_id") or ""),
            message=str(form.get("message") or ""),
            delivery=str(form.get("delivery") or "auto"),
        )
    except Exception as exc:
        result = PBXActionResult(False, "pbx", "Campaign follow-up failed", str(exc))
    return TEMPLATES.TemplateResponse(
        request,
        "pbx/partials/delivery_result.html",
        {"result": _result_context(result)},
    )


async def ui_assignment_report(request: Request) -> HTMLResponse:
    form = await request.form()
    client: PBXClientProtocol = _state(request)["client"]
    try:
        result = await client.report_assignment(
            campaign_id=request.path_params["campaign_id"],
            assignment_id=request.path_params["assignment_id"],
            state=str(form.get("state") or "needs_followup"),
            summary=str(form.get("summary") or ""),
            detail=str(form.get("detail") or ""),
        )
    except Exception as exc:
        result = PBXActionResult(False, "pbx", "Assignment report failed", str(exc))
    return TEMPLATES.TemplateResponse(
        request,
        "pbx/partials/delivery_result.html",
        {"result": _result_context(result)},
    )


async def ui_campaign_finish(request: Request) -> HTMLResponse:
    form = await request.form()
    client: PBXClientProtocol = _state(request)["client"]
    try:
        result = await client.finish_campaign(
            campaign_id=request.path_params["campaign_id"],
            status=str(form.get("status") or "complete"),
            summary=str(form.get("summary") or ""),
            detail=str(form.get("detail") or ""),
        )
    except Exception as exc:
        result = PBXActionResult(False, "pbx", "Campaign finish failed", str(exc))
    return TEMPLATES.TemplateResponse(
        request,
        "pbx/partials/delivery_result.html",
        {"result": _result_context(result)},
    )


async def ui_joplin_create(request: Request) -> HTMLResponse:
    form = await request.form()
    client: PBXClientProtocol = _state(request)["client"]
    try:
        result = await client.create_joplin_document(
            project=str(form.get("project") or "agent-pbx"),
            title=str(form.get("title") or "Agent PBX note"),
            body=str(form.get("body") or ""),
        )
    except Exception as exc:
        result = PBXActionResult(False, "joplin", "Joplin create failed", str(exc))
    return TEMPLATES.TemplateResponse(
        request,
        "pbx/partials/delivery_result.html",
        {"result": _result_context(result)},
    )


async def ui_context_lookup(request: Request) -> HTMLResponse:
    form = await request.form()
    client: PBXClientProtocol = _state(request)["client"]
    agent_id = str(form.get("agent_id") or "")
    kind = str(form.get("kind") or "pr")
    number = _safe_int(form.get("number"))
    pr_context = None
    issue_context = None
    error = None
    if not agent_id or number is None:
        error = "Agent and numeric PR/issue number are required."
    else:
        try:
            if kind == "issue":
                issue_context = await client.issue_context(
                    agent_id=agent_id, issue_number=number
                )
            else:
                pr_context = await client.pr_context(
                    agent_id=agent_id, pr_number=number
                )
        except Exception as exc:
            error = str(exc)
    snap = await _snapshot(request)
    return TEMPLATES.TemplateResponse(
        request,
        "pbx/partials/pr_issue.html",
        {
            "agents": snap.get("agents") or [],
            "pr_context": pr_context,
            "issue_context": issue_context,
            "error": error,
            "selected_agent_id": agent_id,
            "selected_kind": kind,
            "selected_number": number,
        },
    )


async def login_form(request: Request) -> HTMLResponse:
    return TEMPLATES.TemplateResponse(request, "login.html", {})


async def login(request: Request) -> Response:
    form = await request.form()
    user = str(form.get("username") or "")
    password = str(form.get("password") or "")
    expected_user = os.getenv("BASIC_AUTH_USER")
    expected_password = os.getenv("BASIC_AUTH_PASS")
    if not expected_user or not expected_password:
        return RedirectResponse("/", status_code=303)
    if user != expected_user or password != expected_password:
        return HTMLResponse("Invalid credentials", status_code=401)
    raw = base64.b64encode(f"{user}:{password}".encode()).decode()
    resp = RedirectResponse("/", status_code=303)
    resp.set_cookie("session", raw, httponly=True, samesite="lax")
    return resp


async def logout(request: Request) -> Response:
    resp = RedirectResponse("/login", status_code=303)
    resp.delete_cookie("session")
    return resp


def create_app(
    *,
    client: PBXClientProtocol | None = None,
    delivery: DeliveryService | None = None,
    tmux_control: TmuxControlService | None = None,
) -> Starlette:
    pbx_client = client or PBXHTTPClient()
    delivery_service = delivery or DeliveryService(pbx_client)
    tmux_service = tmux_control or TmuxControlService()
    routes = [
        Route("/", index, methods=["GET"]),
        Route("/health", health, methods=["GET"]),
        Route("/events/pbx", events_pbx, methods=["GET"]),
        Route("/ui/agents", ui_agents, methods=["GET"]),
        Route("/ui/thread/{agent_id:str}", ui_thread, methods=["GET"]),
        Route("/ui/thread", ui_thread, methods=["GET"]),
        Route("/ui/campaigns", ui_campaigns, methods=["GET"]),
        Route("/ui/forks", ui_forks, methods=["GET"]),
        Route("/ui/queue", ui_queue, methods=["GET"]),
        Route("/ui/joplin", ui_joplin, methods=["GET"]),
        Route("/ui/pr-issue", ui_pr_issue, methods=["GET"]),
        Route("/ui/health", ui_health, methods=["GET"]),
        Route("/ui/delivery-audit", ui_delivery_audit, methods=["GET"]),
        Route("/ui/tmux/{agent_id:str}", ui_tmux_panel, methods=["GET"]),
        Route("/ui/tmux/{agent_id:str}/config", ui_tmux_config, methods=["POST"]),
        Route("/ui/tmux/{agent_id:str}/key", ui_tmux_key, methods=["POST"]),
        Route("/ui/pbx/send/{agent_id:str}", ui_send, methods=["POST"]),
        Route("/ui/pbx/plan/{agent_id:str}", ui_plan_select, methods=["POST"]),
        Route(
            "/ui/pbx/context-prompt/{agent_id:str}",
            ui_context_prompt,
            methods=["POST"],
        ),
        Route(
            "/ui/pbx/campaigns/{campaign_id:str}/followup/{assignment_id:str}",
            ui_campaign_followup,
            methods=["POST"],
        ),
        Route(
            "/ui/pbx/campaigns/{campaign_id:str}/assignment/{assignment_id:str}",
            ui_assignment_report,
            methods=["POST"],
        ),
        Route(
            "/ui/pbx/campaigns/{campaign_id:str}/finish",
            ui_campaign_finish,
            methods=["POST"],
        ),
        Route("/ui/pbx/joplin/create", ui_joplin_create, methods=["POST"]),
        Route("/ui/pbx/context", ui_context_lookup, methods=["POST"]),
        Route("/login", login_form, methods=["GET"]),
        Route("/login", login, methods=["POST"]),
        Route("/logout", logout, methods=["POST"]),
    ]
    static_dir = ASSET_ROOT / "web" / "static"
    if static_dir.is_dir():
        routes.append(Mount("/static", StaticFiles(directory=static_dir), name="static"))
    brand_dir = ASSET_ROOT / "style" / "necronomicon_brand_pack"
    if brand_dir.is_dir():
        routes.append(
            Mount(
                "/brand",
                StaticFiles(directory=brand_dir),
                name="brand",
            )
        )
    middleware = [
        Middleware(
            CORSMiddleware,
            allow_origins=os.getenv("CORS_ALLOW_ORIGINS", "*").split(","),
            allow_methods=["*"],
            allow_headers=["*"],
            allow_credentials=False,
        ),
        Middleware(RateLimitMiddleware),
        Middleware(BasicAuthMiddleware),
    ]
    app = Starlette(
        debug=os.getenv("DEBUG", "0") == "1",
        routes=routes,
        middleware=middleware,
    )
    app.state.pbx_state = {
        "client": pbx_client,
        "delivery": delivery_service,
        "tmux": tmux_service,
    }
    return app


app = create_app()
