import httpx
import pytest

pytest.importorskip("jinja2")

from server.pbx_app import create_app
from server.pbx_client import PBXActionResult
from server.pbx_delivery import DeliveryService


class FakePBXClient:
    def __init__(self):
        self.queued = []
        self.followups = []

    def browser_safe_config(self):
        return {
            "base_url": "http://127.0.0.1:8767",
            "token_configured": True,
            "operator_agent_id": "operator-web",
        }

    async def snapshot(self):
        return {
            "agents": [
                {
                    "agent_id": "codex-necronomicon",
                    "name": "Codex Necronomicon",
                    "project": "necronomicon",
                    "status": "online",
                    "effective_status": "online",
                    "queued_command_count": 0,
                    "latest_report_status": "done",
                    "latest_report_action_required": True,
                    "metadata": {
                        "pbx_mode": "report",
                        "tmux_pane_id": "%12",
                        "local_codex_host_id": "host-a",
                    },
                }
            ],
            "campaigns": [
                {
                    "campaign_id": "camp-1",
                    "operator_agent_id": "operator-2",
                    "title": "Refactor Necronomicon",
                    "objective": "Implement PBX web UI",
                    "status": "running",
                    "criteria": ["PBX source of truth"],
                    "assignments": [
                        {
                            "assignment_id": "assign-1",
                            "title": "Assignment",
                            "state": "sent",
                            "target_agent_id": "codex-necronomicon",
                        }
                    ],
                }
            ],
            "forks": [
                {
                    "operator_fork_id": "fork-1",
                    "fork_agent_id": "operator-fork",
                    "source_caller_agent_id": "codex-necronomicon",
                    "status": "running",
                    "tmux_pane_id": "%12",
                    "codex_host_id": "host-a",
                    "metadata": {"local_codex_host_id": "host-a"},
                    "edges": [],
                }
            ],
            "joplin": {"available": True, "notebook": "Agent PBX"},
            "health": {
                **self.browser_safe_config(),
                "status": "ok",
                "errors": {},
            },
        }

    async def get_thread(self, agent_id, limit=100):
        return {
            "agent_id": agent_id,
            "events": [
                {
                    "summary": "Final report",
                    "status": "done",
                    "created_at": "2026-06-18T00:00:00Z",
                }
            ],
        }

    async def queue_command(self, *, agent_id, command_type, payload=None):
        self.queued.append((agent_id, command_type, payload or {}))
        return PBXActionResult(True, "queue", f"queued {command_type}")

    async def send_campaign_followup(self, **kwargs):
        self.followups.append(kwargs)
        return PBXActionResult(True, "queue", "follow-up sent")

    async def report_assignment(self, **kwargs):
        return PBXActionResult(True, "pbx", "assignment reported")

    async def finish_campaign(self, **kwargs):
        return PBXActionResult(True, "pbx", "campaign finished")

    async def joplin_status(self):
        return {"available": True, "notebook": "Agent PBX"}

    async def create_joplin_document(self, **kwargs):
        return PBXActionResult(True, "joplin", "note created")

    async def pr_context(self, **kwargs):
        return {"title": "PR context", "findings": []}

    async def issue_context(self, **kwargs):
        return {"title": "Issue context", "notes": []}


class FakeTmux:
    def __init__(self):
        self.sent = []

    def send_input(self, pane_id, message):
        self.sent.append((pane_id, message))


def make_test_app(monkeypatch):
    monkeypatch.setenv("PBX_HOST_ID", "host-a")
    client = FakePBXClient()
    tmux = FakeTmux()
    app = create_app(client=client, delivery=DeliveryService(client, tmux))
    return app, client, tmux


@pytest.mark.anyio("asyncio")
async def test_pbx_home_renders_without_token_leak(monkeypatch):
    monkeypatch.setenv("AGENT_PBX_TOKEN", "super-secret-token")
    app, _client, _tmux = make_test_app(monkeypatch)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as ac:
        resp = await ac.get("/")

    assert resp.status_code == 200
    assert "Necronomicon PBX" in resp.text
    assert 'id="first-run-overlay"' in resp.text
    assert "The switchboard is awake." in resp.text
    assert "Operator Field Guide" in resp.text
    assert "Codex Necronomicon" in resp.text
    assert "super-secret-token" not in resp.text


@pytest.mark.anyio("asyncio")
async def test_legacy_authority_routes_are_not_active(monkeypatch):
    app, _client, _tmux = make_test_app(monkeypatch)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as ac:
        chat = await ac.post("/chat/pm")
        tasks = await ac.get("/api/task_registry/tasks")

    assert chat.status_code == 404
    assert tasks.status_code == 404


@pytest.mark.anyio("asyncio")
async def test_delivery_composer_uses_direct_tmux(monkeypatch):
    app, client, tmux = make_test_app(monkeypatch)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as ac:
        resp = await ac.post(
            "/ui/pbx/send/codex-necronomicon",
            data={"message": "hello", "delivery": "auto"},
        )

    assert resp.status_code == 200
    assert "TMUX" in resp.text
    assert tmux.sent == [("%12", "hello")]
    assert client.queued == []


@pytest.mark.anyio("asyncio")
async def test_campaign_and_pr_issue_fragments_render(monkeypatch):
    app, _client, _tmux = make_test_app(monkeypatch)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as ac:
        campaigns = await ac.get("/ui/campaigns")
        context = await ac.post(
            "/ui/pbx/context",
            data={
                "agent_id": "codex-necronomicon",
                "kind": "pr",
                "number": "7",
            },
        )

    assert campaigns.status_code == 200
    assert "Refactor Necronomicon" in campaigns.text
    assert context.status_code == 200
    assert "PR context" in context.text
