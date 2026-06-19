from __future__ import annotations

import asyncio
import os
from dataclasses import dataclass
from typing import Any, Mapping, Protocol
from urllib.parse import urlsplit, urlunsplit

import httpx


class PBXClientError(RuntimeError):
    """Raised when the Agent PBX service cannot satisfy a request."""


@dataclass(frozen=True)
class PBXActionResult:
    ok: bool
    channel: str
    summary: str
    detail: str = ""
    data: Mapping[str, Any] | None = None


class PBXClientProtocol(Protocol):
    async def snapshot(self) -> dict[str, Any]:
        ...

    async def get_thread(self, agent_id: str, limit: int = 100) -> dict[str, Any]:
        ...

    async def queue_command(
        self,
        *,
        agent_id: str,
        command_type: str,
        payload: Mapping[str, Any] | None = None,
    ) -> PBXActionResult:
        ...

    async def record_delivery_audit(
        self,
        *,
        target: Any,
        message: str,
        delivery: Mapping[str, Any],
    ) -> PBXActionResult:
        ...

    async def send_campaign_followup(
        self,
        *,
        campaign_id: str,
        target_agent_id: str,
        message: str,
        assignment_id: str | None = None,
        delivery: str = "auto",
    ) -> PBXActionResult:
        ...

    async def report_assignment(
        self,
        *,
        campaign_id: str,
        assignment_id: str,
        state: str,
        summary: str,
        detail: str,
    ) -> PBXActionResult:
        ...

    async def finish_campaign(
        self,
        *,
        campaign_id: str,
        status: str,
        summary: str,
        detail: str,
    ) -> PBXActionResult:
        ...

    async def joplin_status(self) -> dict[str, Any]:
        ...

    async def create_joplin_document(
        self, *, title: str, body: str, project: str
    ) -> PBXActionResult:
        ...

    async def pr_context(self, *, agent_id: str, pr_number: int) -> dict[str, Any]:
        ...

    async def issue_context(
        self, *, agent_id: str, issue_number: int
    ) -> dict[str, Any]:
        ...

    def browser_safe_config(self) -> dict[str, Any]:
        ...


def _env_url() -> str:
    raw = (
        os.getenv("AGENT_PBX_URL")
        or os.getenv("AGENT_PBX_SERVER_URL")
        or os.getenv("PBX_SERVER_URL")
        or "http://127.0.0.1:8767"
    )
    return raw.rstrip("/")


def _safe_url(value: str) -> str:
    """Return a URL safe to display in the browser."""

    try:
        parts = urlsplit(value)
    except Exception:
        return ""
    netloc = parts.hostname or ""
    if parts.port:
        netloc = f"{netloc}:{parts.port}"
    return urlunsplit((parts.scheme, netloc, parts.path.rstrip("/"), "", ""))


def _result_list(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if not isinstance(payload, dict):
        return []
    for key in ("result", "agents", "campaigns", "forks", "items", "data"):
        value = payload.get(key)
        if isinstance(value, list):
            return [item for item in value if isinstance(item, dict)]
    return []


def _result_dict(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return {}
    value = payload.get("result")
    if isinstance(value, dict):
        return value
    return payload


def _thread_payload(agent_id: str, payload: Any) -> dict[str, Any]:
    if isinstance(payload, list):
        return {"agent_id": agent_id, "events": _result_list(payload)}
    data = _result_dict(payload)
    if "events" not in data and "reports" not in data:
        result = payload.get("result") if isinstance(payload, dict) else None
        if isinstance(result, list):
            data = {**data, "events": _result_list(result)}
    data.setdefault("agent_id", agent_id)
    return data


class PBXHTTPClient:
    """
    Small server-side Agent PBX HTTP client.

    The browser never receives AGENT_PBX_TOKEN. The client intentionally treats
    the PBX service as the source of truth and returns derived, browser-safe
    snapshots to the HTMX layer.
    """

    def __init__(
        self,
        base_url: str | None = None,
        token: str | None = None,
        *,
        operator_agent_id: str | None = None,
        timeout: float = 3.0,
    ) -> None:
        self.base_url = (base_url or _env_url()).rstrip("/")
        self.token = token if token is not None else os.getenv("AGENT_PBX_TOKEN")
        self.operator_agent_id = (
            operator_agent_id
            or os.getenv("AGENT_PBX_OPERATOR_ID")
            or os.getenv("AGENT_PBX_AGENT_ID")
            or "web-operator"
        )
        self.timeout = timeout

    def browser_safe_config(self) -> dict[str, Any]:
        return {
            "base_url": _safe_url(self.base_url),
            "token_configured": bool(self.token),
            "operator_agent_id": self.operator_agent_id,
        }

    def _headers(self) -> dict[str, str]:
        headers = {"accept": "application/json"}
        if self.token:
            headers["authorization"] = f"Bearer {self.token}"
        return headers

    async def _request_json(
        self,
        method: str,
        path: str,
        *,
        json_payload: Mapping[str, Any] | None = None,
    ) -> Any:
        url = f"{self.base_url}{path}"
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.request(
                method,
                url,
                headers=self._headers(),
                json=dict(json_payload or {}) if json_payload is not None else None,
            )
        resp.raise_for_status()
        return resp.json()

    async def _first_json(
        self,
        method: str,
        candidates: tuple[str, ...],
        *,
        json_payload: Mapping[str, Any] | None = None,
    ) -> Any:
        last_error: Exception | None = None
        for path in candidates:
            try:
                return await self._request_json(
                    method, path, json_payload=json_payload
                )
            except Exception as exc:
                last_error = exc
        raise PBXClientError(str(last_error or "Agent PBX request failed"))

    async def list_agents(self) -> list[dict[str, Any]]:
        payload = await self._first_json(
            "GET",
            (
                "/v1/agents",
                "/api/operator/agents",
                "/api/agents",
                "/agents",
            ),
        )
        return _result_list(payload)

    async def campaign_status(self) -> list[dict[str, Any]]:
        payload = await self._first_json(
            "GET",
            (
                "/v1/operator/campaigns",
                "/api/operator/campaigns",
                "/api/campaigns",
                "/campaigns",
            ),
        )
        return _result_list(payload)

    async def list_forks(self) -> list[dict[str, Any]]:
        payload = await self._first_json(
            "GET",
            (
                "/v1/operator/forks",
                "/api/operator/forks",
                "/api/forks",
                "/forks",
            ),
        )
        return _result_list(payload)

    async def joplin_status(self) -> dict[str, Any]:
        payload = await self._first_json(
            "GET",
            (
                "/v1/joplin/status",
                "/api/joplin/status",
                "/api/operator/joplin/status",
                "/joplin/status",
            ),
        )
        return _result_dict(payload)

    async def snapshot(self) -> dict[str, Any]:
        status = self.browser_safe_config()
        errors: dict[str, str] = {}

        async def load(name: str, fn):
            try:
                return await fn()
            except Exception as exc:
                errors[name] = str(exc)
                return [] if name != "joplin" else {"available": False}

        agents, campaigns, forks, joplin = await asyncio.gather(
            load("agents", self.list_agents),
            load("campaigns", self.campaign_status),
            load("forks", self.list_forks),
            load("joplin", self.joplin_status),
        )
        return {
            "agents": agents,
            "campaigns": campaigns,
            "forks": forks,
            "joplin": joplin,
            "health": {
                **status,
                "status": "degraded" if errors else "ok",
                "errors": errors,
            },
        }

    async def get_thread(self, agent_id: str, limit: int = 100) -> dict[str, Any]:
        payload = await self._first_json(
            "GET",
            (
                f"/v1/agents/{agent_id}/thread?limit={limit}",
                f"/api/operator/thread/{agent_id}?limit={limit}",
                f"/api/agents/{agent_id}/thread?limit={limit}",
                f"/agents/{agent_id}/thread?limit={limit}",
            ),
        )
        return _thread_payload(agent_id, payload)

    async def queue_command(
        self,
        *,
        agent_id: str,
        command_type: str,
        payload: Mapping[str, Any] | None = None,
    ) -> PBXActionResult:
        data = await self._first_json(
            "POST",
            (
                "/v1/commands",
                "/api/operator/queue_command",
                "/api/queue_command",
                "/api/commands",
            ),
            json_payload={
                "agent_id": agent_id,
                "type": command_type,
                "payload": dict(payload or {}),
            },
        )
        return PBXActionResult(
            ok=True,
            channel="queue",
            summary=f"Queued {command_type} for {agent_id}",
            data=_result_dict(data),
        )

    async def record_delivery_audit(
        self,
        *,
        target: Any,
        message: str,
        delivery: Mapping[str, Any],
    ) -> PBXActionResult:
        project = "agent-pbx"
        metadata = getattr(target, "metadata", {}) or {}
        if isinstance(metadata, Mapping):
            project = str(metadata.get("project") or project)
        agent_id = getattr(target, "agent_id", "")
        pane_id = delivery.get("tmux_pane_id") if isinstance(delivery, Mapping) else ""
        data = await self._first_json(
            "POST",
            (
                f"/v1/agents/{self.operator_agent_id}/reports",
                f"/api/agents/{self.operator_agent_id}/reports",
            ),
            json_payload={
                "project": project,
                "status": "sent",
                "summary": f"Direct tmux send to {agent_id}",
                "detail": (
                    "Necronomicon web UI delivered input directly to tmux "
                    f"pane {pane_id or 'unknown'}."
                ),
                "metadata": {
                    "source": "necronomicon_web_ui",
                    "target_agent_id": agent_id,
                    "message_preview": message[:240],
                    "delivery": dict(delivery),
                },
            },
        )
        return PBXActionResult(
            ok=True,
            channel="pbx",
            summary=f"Recorded direct tmux audit for {agent_id}",
            data=_result_dict(data),
        )

    async def send_campaign_followup(
        self,
        *,
        campaign_id: str,
        target_agent_id: str,
        message: str,
        assignment_id: str | None = None,
        delivery: str = "auto",
    ) -> PBXActionResult:
        data = await self._first_json(
            "POST",
            (
                f"/v1/operator/campaigns/{campaign_id}/followups",
                "/api/operator/send_followup",
                "/api/campaigns/send_followup",
            ),
            json_payload={
                "operator_agent_id": self.operator_agent_id,
                "campaign_id": campaign_id,
                "target_agent_id": target_agent_id,
                "assignment_id": assignment_id,
                "message": message,
                "delivery": delivery,
            },
        )
        return PBXActionResult(
            ok=True,
            channel=delivery,
            summary=f"Follow-up sent to {target_agent_id}",
            data=_result_dict(data),
        )

    async def report_assignment(
        self,
        *,
        campaign_id: str,
        assignment_id: str,
        state: str,
        summary: str,
        detail: str,
    ) -> PBXActionResult:
        data = await self._first_json(
            "POST",
            (
                (
                    f"/v1/operator/campaigns/{campaign_id}/assignments/"
                    f"{assignment_id}/report"
                ),
                "/api/operator/report_assignment",
                "/api/campaigns/report_assignment",
            ),
            json_payload={
                "operator_agent_id": self.operator_agent_id,
                "campaign_id": campaign_id,
                "assignment_id": assignment_id,
                "state": state,
                "summary": summary,
                "detail": detail,
            },
        )
        return PBXActionResult(
            ok=True,
            channel="pbx",
            summary=f"Assignment {assignment_id} marked {state}",
            data=_result_dict(data),
        )

    async def finish_campaign(
        self,
        *,
        campaign_id: str,
        status: str,
        summary: str,
        detail: str,
    ) -> PBXActionResult:
        data = await self._first_json(
            "POST",
            (
                f"/v1/operator/campaigns/{campaign_id}/finish",
                "/api/operator/finish_campaign",
                "/api/campaigns/finish",
            ),
            json_payload={
                "operator_agent_id": self.operator_agent_id,
                "campaign_id": campaign_id,
                "status": status,
                "summary": summary,
                "detail": detail,
            },
        )
        return PBXActionResult(
            ok=True,
            channel="pbx",
            summary=f"Campaign {campaign_id} finished as {status}",
            data=_result_dict(data),
        )

    async def create_joplin_document(
        self, *, title: str, body: str, project: str
    ) -> PBXActionResult:
        data = await self._first_json(
            "POST",
            (
                "/v1/joplin/documents",
                "/api/joplin/create_document",
                "/api/operator/joplin/create_document",
            ),
            json_payload={
                "agent_id": self.operator_agent_id,
                "project": project,
                "title": title,
                "body": body,
            },
        )
        return PBXActionResult(
            ok=True,
            channel="joplin",
            summary=f"Joplin document created: {title}",
            data=_result_dict(data),
        )

    async def pr_context(self, *, agent_id: str, pr_number: int) -> dict[str, Any]:
        payload = await self._first_json(
            "GET",
            (
                f"/v1/agents/{agent_id}/pull-requests/{pr_number}",
                f"/api/pr/{agent_id}/{pr_number}",
                f"/api/operator/pr_context/{agent_id}/{pr_number}",
            ),
        )
        return _result_dict(payload)

    async def issue_context(
        self, *, agent_id: str, issue_number: int
    ) -> dict[str, Any]:
        payload = await self._first_json(
            "GET",
            (
                f"/v1/agents/{agent_id}/issues/{issue_number}",
                f"/api/issue/{agent_id}/{issue_number}",
                f"/api/operator/issue_context/{agent_id}/{issue_number}",
            ),
        )
        return _result_dict(payload)
