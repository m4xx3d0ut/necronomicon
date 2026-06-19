import pytest

from server.pbx_client import PBXActionResult
from server.pbx_delivery import DeliveryService, DeliveryTarget, resolve_delivery


class FakePBXClient:
    def __init__(self):
        self.queued = []
        self.audits = []

    async def queue_command(self, *, agent_id, command_type, payload=None):
        self.queued.append(
            {
                "agent_id": agent_id,
                "command_type": command_type,
                "payload": payload or {},
            }
        )
        return PBXActionResult(True, "queue", f"queued {command_type}")

    async def record_delivery_audit(self, *, target, message, delivery):
        self.audits.append(
            {
                "agent_id": target.agent_id,
                "message": message,
                "delivery": delivery,
            }
        )
        return PBXActionResult(True, "pbx", "audit recorded")


class FakeTmux:
    def __init__(self, fail=False):
        self.fail = fail
        self.sent = []

    def send_input(self, pane_id, message):
        if self.fail:
            raise RuntimeError("tmux unavailable")
        self.sent.append((pane_id, message))


def test_auto_delivery_selects_same_host_report_mode_tmux(monkeypatch):
    monkeypatch.setenv("PBX_HOST_ID", "host-a")
    target = DeliveryTarget(
        agent_id="codex-a",
        metadata={
            "pbx_mode": "report",
            "tmux_pane_id": "%12",
            "local_codex_host_id": "host-a",
        },
    )

    decision = resolve_delivery(target, "auto")

    assert decision.channel == "tmux"
    assert decision.tmux_pane_id == "%12"


def test_auto_delivery_uses_queue_for_nohup_even_with_tmux(monkeypatch):
    monkeypatch.setenv("PBX_HOST_ID", "host-a")
    target = DeliveryTarget(
        agent_id="codex-a",
        metadata={
            "pbx_mode": "nohup",
            "tmux_pane_id": "%12",
            "local_codex_host_id": "host-a",
        },
    )

    decision = resolve_delivery(target, "auto")

    assert decision.channel == "queue"
    assert "nohup" in decision.reason


def test_direct_toggle_disables_auto_tmux(monkeypatch):
    monkeypatch.setenv("PBX_HOST_ID", "host-a")
    target = DeliveryTarget(
        agent_id="codex-a",
        metadata={
            "pbx_mode": "report",
            "tmux_pane_id": "%12",
            "local_codex_host_id": "host-a",
            "tmux_direct_enabled": False,
        },
    )

    decision = resolve_delivery(target, "auto")

    assert decision.channel == "queue"
    assert "disabled" in decision.reason


@pytest.mark.anyio("asyncio")
async def test_delivery_service_falls_back_to_queue_when_tmux_fails(monkeypatch):
    monkeypatch.setenv("PBX_HOST_ID", "host-a")
    pbx = FakePBXClient()
    service = DeliveryService(pbx, FakeTmux(fail=True))
    target = DeliveryTarget(
        agent_id="codex-a",
        metadata={
            "pbx_mode": "report",
            "tmux_pane_id": "%12",
            "local_codex_host_id": "host-a",
        },
    )

    result = await service.deliver(target=target, message="hello", requested="auto")

    assert result.channel == "queue"
    assert "fallback" in result.summary.lower()
    assert pbx.queued == [
        {
            "agent_id": "codex-a",
            "command_type": "send_input",
            "payload": {
                "message": "hello",
                "fallback_from": "tmux",
                "fallback_reason": "tmux unavailable",
                "requested_delivery": "auto",
                "tmux_pane_id": "%12",
            },
        }
    ]
    assert len(service.audit_log.recent()) == 1


@pytest.mark.anyio("asyncio")
async def test_delivery_service_uses_direct_tmux_with_audit(monkeypatch):
    monkeypatch.setenv("PBX_HOST_ID", "host-a")
    pbx = FakePBXClient()
    tmux = FakeTmux()
    service = DeliveryService(pbx, tmux)
    target = DeliveryTarget(
        agent_id="codex-a",
        metadata={
            "pbx_mode": "report",
            "tmux_pane_id": "%12",
            "local_codex_host_id": "host-a",
        },
    )

    result = await service.deliver(target=target, message="hello", requested="auto")

    assert result.channel == "tmux"
    assert tmux.sent == [("%12", "hello")]
    assert pbx.queued == []
    assert pbx.audits[0]["agent_id"] == "codex-a"
    assert result.data["audit"]["summary"] == "audit recorded"
    assert service.audit_log.recent()[0]["tmux_pane_id"] == "%12"


@pytest.mark.anyio("asyncio")
async def test_delivery_service_preserves_multiline_and_slash_command(monkeypatch):
    monkeypatch.setenv("PBX_HOST_ID", "host-a")
    pbx = FakePBXClient()
    tmux = FakeTmux()
    service = DeliveryService(pbx, tmux)
    target = DeliveryTarget(
        agent_id="codex-a",
        metadata={
            "pbx_mode": "report",
            "tmux_pane_id": "%12",
            "local_codex_host_id": "host-a",
        },
    )
    message = "/status\nsecond line"

    result = await service.deliver(target=target, message=message, requested="tmux")

    assert result.channel == "tmux"
    assert tmux.sent == [("%12", message)]
