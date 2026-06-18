from __future__ import annotations

import os
import re
import socket
import subprocess
from dataclasses import dataclass
from typing import Any, Mapping, Protocol

from .pbx_client import PBXActionResult, PBXClientProtocol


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

    def send_input(self, pane_id: str, message: str) -> None:
        if not TMUX_PANE_RE.match(pane_id):
            raise ValueError("invalid tmux pane id")
        text = (message or "").rstrip("\n") + "\n"
        buffer_name = f"necronomicon-pbx-{os.getpid()}"
        subprocess.run(
            ["tmux", "load-buffer", "-b", buffer_name, "-"],
            input=text,
            text=True,
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        try:
            subprocess.run(
                ["tmux", "paste-buffer", "-b", buffer_name, "-t", pane_id],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
            )
        finally:
            subprocess.run(
                ["tmux", "delete-buffer", "-b", buffer_name],
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )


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
        and target.pbx_mode == "report"
        and is_same_host(target)
    )
    if mode == "queue":
        return DeliveryDecision(mode, "queue", "explicit queue delivery")
    if mode == "tmux":
        if can_tmux:
            return DeliveryDecision(mode, "tmux", "explicit tmux delivery", pane_id)
        return DeliveryDecision(mode, "queue", "tmux unavailable; queue fallback")
    if can_tmux:
        return DeliveryDecision(mode, "tmux", "auto selected same-host tmux", pane_id)
    if target.is_nohup:
        return DeliveryDecision(mode, "queue", "auto selected queue for nohup")
    if target.pbx_mode != "report":
        return DeliveryDecision(
            mode, "queue", f"auto selected queue for {target.pbx_mode}"
        )
    if not pane_id:
        return DeliveryDecision(mode, "queue", "auto selected queue; no tmux pane")
    return DeliveryDecision(mode, "queue", "auto selected queue; non-local pane")


class DeliveryService:
    def __init__(
        self,
        pbx_client: PBXClientProtocol,
        tmux_sender: TmuxSenderProtocol | None = None,
    ) -> None:
        self.pbx_client = pbx_client
        self.tmux_sender = tmux_sender or TmuxSender()

    async def deliver(
        self,
        *,
        target: DeliveryTarget,
        message: str,
        requested: str = "auto",
    ) -> PBXActionResult:
        decision = resolve_delivery(target, requested)
        if decision.channel == "tmux" and decision.tmux_pane_id:
            try:
                self.tmux_sender.send_input(decision.tmux_pane_id, message)
                return PBXActionResult(
                    ok=True,
                    channel="tmux",
                    summary=f"Sent directly to tmux pane {decision.tmux_pane_id}",
                    detail=decision.reason,
                    data={"delivery": decision.__dict__},
                )
            except Exception as exc:
                queued = await self.pbx_client.queue_command(
                    agent_id=target.agent_id,
                    command_type="send_input",
                    payload={"message": message, "fallback_from": "tmux"},
                )
                return PBXActionResult(
                    ok=queued.ok,
                    channel="queue",
                    summary="Tmux delivery failed; queued fallback",
                    detail=str(exc),
                    data={"delivery": decision.__dict__, "queue": queued.data or {}},
                )
        queued = await self.pbx_client.queue_command(
            agent_id=target.agent_id,
            command_type="send_input",
            payload={"message": message},
        )
        return PBXActionResult(
            ok=queued.ok,
            channel="queue",
            summary=queued.summary,
            detail=decision.reason,
            data={"delivery": decision.__dict__, "queue": queued.data or {}},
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
    return DeliveryTarget(agent_id=agent_id, metadata=merged, fork=selected_fork)
