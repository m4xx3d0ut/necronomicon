from __future__ import annotations

import os
import logging
import re
import socket
import time
from dataclasses import dataclass
from typing import Any, Mapping, Protocol

from .pbx_client import PBXActionResult, PBXClientProtocol
from .pbx_tmux import send_text


logger = logging.getLogger("necronomicon.pbx.delivery")

TMUX_PANE_RE = re.compile(r"^(%[0-9]+|[A-Za-z0-9_.:-]+)$")


@dataclass(frozen=True)
class DeliveryTarget:
    agent_id: str
    metadata: Mapping[str, Any]
    fork: Mapping[str, Any] | None = None

    @property
    def tmux_pane_id(self) -> str | None:
        value = self.metadata.get("tmux_pane_id")
        if value:
            return str(value)
        if self.fork:
            value = self.fork.get("tmux_pane_id")
            if value:
                return str(value)
        return None

    @property
    def pbx_mode(self) -> str:
        return str(self.metadata.get("pbx_mode") or "report").lower()

    @property
    def is_nohup(self) -> bool:
        explicit = self.metadata.get("pbx_nohup_explicit")
        return self.pbx_mode == "nohup" or explicit is True

    @property
    def tmux_direct_enabled(self) -> bool:
        return self.metadata.get("tmux_direct_enabled") is not False


@dataclass(frozen=True)
class DeliveryDecision:
    requested: str
    channel: str
    reason: str
    tmux_pane_id: str | None = None


class TmuxSenderProtocol(Protocol):
    def send_input(self, pane_id: str, message: str) -> None:
        ...


class TmuxSender:
    """Direct local tmux delivery for same-host report-mode forks."""

    def __init__(self, tmux_bin: str = "tmux") -> None:
        self.tmux_bin = tmux_bin

    def send_input(self, pane_id: str, message: str) -> None:
        send_text(pane_id, message or "", tmux_bin=self.tmux_bin)


def local_host_ids() -> set[str]:
    out = {socket.gethostname()}
    for env_name in ("AGENT_PBX_HOST_ID", "PBX_HOST_ID", "HOSTNAME"):
        raw = os.getenv(env_name)
        if raw:
            out.add(raw)
    return {item for item in out if item}


def _metadata_host_ids(target: DeliveryTarget) -> set[str]:
    values: set[str] = set()
    for source in (target.metadata, target.fork or {}):
        for key in ("local_codex_host_id", "codex_host_id", "host_id"):
            raw = source.get(key)
            if raw:
                values.add(str(raw))
    return values


def is_same_host(target: DeliveryTarget) -> bool:
    if target.metadata.get("same_host") is True:
        return True
    remote_hosts = _metadata_host_ids(target)
    if not remote_hosts:
        return False
    return bool(remote_hosts & local_host_ids())


def resolve_delivery(
    target: DeliveryTarget, requested: str = "auto"
) -> DeliveryDecision:
    mode = (requested or "auto").strip().lower()
    if mode not in {"auto", "tmux", "queue"}:
        mode = "auto"
    pane_id = target.tmux_pane_id
    can_tmux = (
        bool(pane_id)
        and TMUX_PANE_RE.match(pane_id or "") is not None
        and not target.is_nohup
        and target.tmux_direct_enabled
        and target.pbx_mode == "report"
        and is_same_host(target)
    )
    if mode == "queue":
        return DeliveryDecision(mode, "queue", "explicit queue delivery")
    if mode == "tmux":
        if can_tmux:
            return DeliveryDecision(mode, "tmux", "explicit tmux delivery", pane_id)
        if not target.tmux_direct_enabled:
            return DeliveryDecision(
                mode, "queue", "tmux disabled for agent; queue fallback"
            )
        return DeliveryDecision(mode, "queue", "tmux unavailable; queue fallback")
    if can_tmux:
        return DeliveryDecision(mode, "tmux", "auto selected same-host tmux", pane_id)
    if not target.tmux_direct_enabled:
        return DeliveryDecision(
            mode, "queue", "auto selected queue; tmux disabled for agent"
        )
    if target.is_nohup:
        return DeliveryDecision(mode, "queue", "auto selected queue for nohup")
    if target.pbx_mode != "report":
        return DeliveryDecision(
            mode, "queue", f"auto selected queue for {target.pbx_mode}"
        )
    if not pane_id:
        return DeliveryDecision(mode, "queue", "auto selected queue; no tmux pane")
    return DeliveryDecision(mode, "queue", "auto selected queue; non-local pane")


@dataclass(frozen=True)
class DeliveryRecord:
    agent_id: str
    requested: str
    channel: str
    ok: bool
    summary: str
    detail: str
    tmux_pane_id: str | None
    fallback_reason: str | None
    created_at: float
    data: Mapping[str, Any]

    def browser_dict(self) -> dict[str, Any]:
        return {
            "agent_id": self.agent_id,
            "requested": self.requested,
            "channel": self.channel,
            "ok": self.ok,
            "summary": self.summary,
            "detail": self.detail,
            "tmux_pane_id": self.tmux_pane_id,
            "fallback_reason": self.fallback_reason,
            "created_at": self.created_at,
            "data": dict(self.data),
        }


class DeliveryAuditLog:
    def __init__(self, limit: int = 50) -> None:
        self.limit = limit
        self.records: list[DeliveryRecord] = []

    def append(self, record: DeliveryRecord) -> None:
        self.records.append(record)
        self.records = self.records[-self.limit :]

    def recent(self) -> list[dict[str, Any]]:
        return [record.browser_dict() for record in reversed(self.records)]


class DeliveryService:
    def __init__(
        self,
        pbx_client: PBXClientProtocol,
        tmux_sender: TmuxSenderProtocol | None = None,
        audit_log: DeliveryAuditLog | None = None,
    ) -> None:
        self.pbx_client = pbx_client
        self.tmux_sender = tmux_sender or TmuxSender()
        self.audit_log = audit_log or DeliveryAuditLog()

    def _record(
        self,
        *,
        target: DeliveryTarget,
        result: PBXActionResult,
        decision: DeliveryDecision,
        fallback_reason: str | None = None,
    ) -> PBXActionResult:
        record = DeliveryRecord(
            agent_id=target.agent_id,
            requested=decision.requested,
            channel=result.channel,
            ok=result.ok,
            summary=result.summary,
            detail=result.detail,
            tmux_pane_id=decision.tmux_pane_id,
            fallback_reason=fallback_reason,
            created_at=time.time(),
            data=result.data or {},
        )
        self.audit_log.append(record)
        logger.info(
            "pbx_delivery_result",
            extra={
                "agent_id": record.agent_id,
                "requested": record.requested,
                "channel": record.channel,
                "ok": record.ok,
                "tmux_pane_id": record.tmux_pane_id,
                "fallback_reason": record.fallback_reason,
            },
        )
        result_data = {**(result.data or {}), "record": record.browser_dict()}
        return PBXActionResult(
            ok=result.ok,
            channel=result.channel,
            summary=result.summary,
            detail=result.detail,
            data=result_data,
        )

    async def _record_direct_audit(
        self,
        *,
        target: DeliveryTarget,
        message: str,
        decision: DeliveryDecision,
    ) -> dict[str, Any]:
        audit = getattr(self.pbx_client, "record_delivery_audit", None)
        if audit is None:
            return {"ok": False, "summary": "PBX audit endpoint unavailable"}
        try:
            result = await audit(
                target=target,
                message=message,
                delivery=decision.__dict__,
            )
            return {
                "ok": result.ok,
                "channel": result.channel,
                "summary": result.summary,
                "detail": result.detail,
                "data": dict(result.data or {}),
            }
        except Exception as exc:  # noqa: BLE001 - direct send already succeeded.
            return {"ok": False, "summary": "PBX audit failed", "detail": str(exc)}

    async def deliver(
        self,
        *,
        target: DeliveryTarget,
        message: str,
        requested: str = "auto",
    ) -> PBXActionResult:
        decision = resolve_delivery(target, requested)
        logger.info(
            "pbx_delivery_decision",
            extra={
                "agent_id": target.agent_id,
                "requested": requested,
                "channel": decision.channel,
                "reason": decision.reason,
                "tmux_pane_id": decision.tmux_pane_id,
            },
        )
        if decision.channel == "tmux" and decision.tmux_pane_id:
            try:
                self.tmux_sender.send_input(decision.tmux_pane_id, message)
                audit = await self._record_direct_audit(
                    target=target,
                    message=message,
                    decision=decision,
                )
                return self._record(
                    target=target,
                    decision=decision,
                    result=PBXActionResult(
                        ok=True,
                        channel="tmux",
                        summary=(
                            "Sent directly to tmux pane "
                            f"{decision.tmux_pane_id}"
                        ),
                        detail=decision.reason,
                        data={"delivery": decision.__dict__, "audit": audit},
                    ),
                )
            except Exception as exc:
                fallback_payload = {
                    "message": message,
                    "fallback_from": "tmux",
                    "fallback_reason": str(exc),
                    "requested_delivery": decision.requested,
                    "tmux_pane_id": decision.tmux_pane_id,
                }
                queued = await self.pbx_client.queue_command(
                    agent_id=target.agent_id,
                    command_type="send_input",
                    payload=fallback_payload,
                )
                return self._record(
                    target=target,
                    decision=decision,
                    fallback_reason=str(exc),
                    result=PBXActionResult(
                        ok=queued.ok,
                        channel="queue",
                        summary="Tmux delivery failed; queued fallback",
                        detail=str(exc),
                        data={
                            "delivery": decision.__dict__,
                            "queue": queued.data or {},
                        },
                    ),
                )
        queued = await self.pbx_client.queue_command(
            agent_id=target.agent_id,
            command_type="send_input",
            payload={"message": message},
        )
        return self._record(
            target=target,
            decision=decision,
            result=PBXActionResult(
                ok=queued.ok,
                channel="queue",
                summary=queued.summary,
                detail=decision.reason,
                data={"delivery": decision.__dict__, "queue": queued.data or {}},
            ),
        )


def target_for_agent(
    agent: Mapping[str, Any], forks: list[Mapping[str, Any]] | None = None
) -> DeliveryTarget:
    agent_id = str(agent.get("agent_id") or agent.get("id") or "")
    agent_meta = (
        agent.get("metadata") if isinstance(agent.get("metadata"), dict) else {}
    )
    selected_fork: Mapping[str, Any] | None = None
    for fork in forks or []:
        if fork.get("source_caller_agent_id") == agent_id:
            selected_fork = fork
            break
        if fork.get("fork_agent_id") == agent_id:
            selected_fork = fork
            break
    fork_meta = (
        selected_fork.get("metadata")
        if selected_fork and isinstance(selected_fork.get("metadata"), dict)
        else {}
    )
    merged = {**agent_meta, **fork_meta}
    if selected_fork and selected_fork.get("tmux_pane_id"):
        merged.setdefault("tmux_pane_id", selected_fork.get("tmux_pane_id"))
    if selected_fork and selected_fork.get("codex_host_id"):
        merged.setdefault("codex_host_id", selected_fork.get("codex_host_id"))
    if agent.get("project"):
        merged.setdefault("project", agent.get("project"))
    return DeliveryTarget(agent_id=agent_id, metadata=merged, fork=selected_fork)
