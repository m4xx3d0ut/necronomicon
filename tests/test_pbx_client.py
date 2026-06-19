from typing import Any, Mapping

import pytest

from server.pbx_client import PBXHTTPClient
from server.pbx_delivery import DeliveryTarget


def test_browser_safe_config_redacts_token_and_userinfo():
    client = PBXHTTPClient(
        base_url="http://user:password@127.0.0.1:8767",
        token="super-secret-token",
        operator_agent_id="operator-web",
    )

    data = client.browser_safe_config()

    assert data["token_configured"] is True
    assert data["base_url"] == "http://127.0.0.1:8767"
    assert "super-secret-token" not in str(data)
    assert "password" not in str(data)


class RecordingPBXClient(PBXHTTPClient):
    def __init__(self, responses: Mapping[str, Any]):
        super().__init__(
            base_url="http://127.0.0.1:8767",
            token="server-token",
            operator_agent_id="operator-web",
        )
        self.responses = dict(responses)
        self.requests: list[tuple[str, str, Mapping[str, Any] | None]] = []

    async def _request_json(self, method, path, *, json_payload=None):
        self.requests.append((method, path, json_payload))
        if path not in self.responses:
            raise RuntimeError(f"unexpected path {path}")
        return self.responses[path]


@pytest.mark.anyio("asyncio")
async def test_list_agents_prefers_v1_agents_endpoint():
    client = RecordingPBXClient({"/v1/agents": [{"agent_id": "a"}]})

    agents = await client.list_agents()

    assert agents == [{"agent_id": "a"}]
    assert client.requests[0] == ("GET", "/v1/agents", None)


@pytest.mark.anyio("asyncio")
async def test_get_thread_prefers_v1_and_normalizes_plain_list():
    client = RecordingPBXClient(
        {"/v1/agents/a/thread?limit=20": [{"summary": "done"}]}
    )

    thread = await client.get_thread("a", limit=20)

    assert thread == {"agent_id": "a", "events": [{"summary": "done"}]}
    assert client.requests[0] == ("GET", "/v1/agents/a/thread?limit=20", None)


@pytest.mark.anyio("asyncio")
async def test_queue_command_posts_v1_commands_with_type_field():
    client = RecordingPBXClient({"/v1/commands": {"command_id": "cmd-1"}})

    result = await client.queue_command(
        agent_id="a",
        command_type="send_input",
        payload={"message": "hi"},
    )

    assert result.ok is True
    assert client.requests[0] == (
        "POST",
        "/v1/commands",
        {
            "agent_id": "a",
            "type": "send_input",
            "payload": {"message": "hi"},
        },
    )


@pytest.mark.anyio("asyncio")
async def test_campaigns_and_forks_prefer_v1_operator_routes():
    client = RecordingPBXClient(
        {
            "/v1/operator/campaigns": [{"campaign_id": "camp"}],
            "/v1/operator/forks": [{"operator_fork_id": "fork"}],
        }
    )

    campaigns = await client.campaign_status()
    forks = await client.list_forks()

    assert campaigns == [{"campaign_id": "camp"}]
    assert forks == [{"operator_fork_id": "fork"}]
    assert client.requests[0] == ("GET", "/v1/operator/campaigns", None)
    assert client.requests[1] == ("GET", "/v1/operator/forks", None)


@pytest.mark.anyio("asyncio")
async def test_campaign_actions_prefer_v1_operator_routes():
    client = RecordingPBXClient(
        {
            "/v1/operator/campaigns/camp/followups": {"ok": True},
            "/v1/operator/campaigns/camp/assignments/assign/report": {"ok": True},
            "/v1/operator/campaigns/camp/finish": {"ok": True},
        }
    )

    await client.send_campaign_followup(
        campaign_id="camp",
        assignment_id="assign",
        target_agent_id="a",
        message="hello",
        delivery="auto",
    )
    await client.report_assignment(
        campaign_id="camp",
        assignment_id="assign",
        state="complete",
        summary="done",
        detail="detail",
    )
    await client.finish_campaign(
        campaign_id="camp",
        status="complete",
        summary="done",
        detail="detail",
    )

    assert client.requests[0][1] == "/v1/operator/campaigns/camp/followups"
    assert client.requests[0][2]["message"] == "hello"
    assert (
        client.requests[1][1]
        == "/v1/operator/campaigns/camp/assignments/assign/report"
    )
    assert client.requests[1][2]["state"] == "complete"
    assert client.requests[2][1] == "/v1/operator/campaigns/camp/finish"
    assert client.requests[2][2]["status"] == "complete"


@pytest.mark.anyio("asyncio")
async def test_joplin_routes_prefer_v1():
    client = RecordingPBXClient(
        {
            "/v1/joplin/status": {"available": True},
            "/v1/joplin/documents": {"note_id": "note"},
        }
    )

    status = await client.joplin_status()
    await client.create_joplin_document(
        project="agent-pbx", title="Title", body="Body"
    )

    assert status == {"available": True}
    assert client.requests[0] == ("GET", "/v1/joplin/status", None)
    assert client.requests[1][1] == "/v1/joplin/documents"
    assert client.requests[1][2]["title"] == "Title"


@pytest.mark.anyio("asyncio")
async def test_pr_and_issue_context_prefer_v1_read_only_routes():
    client = RecordingPBXClient(
        {
            "/v1/agents/a/pull-requests/7": {"number": 7},
            "/v1/agents/a/issues/8": {"number": 8},
        }
    )

    pr = await client.pr_context(agent_id="a", pr_number=7)
    issue = await client.issue_context(agent_id="a", issue_number=8)

    assert pr == {"number": 7}
    assert issue == {"number": 8}
    assert client.requests[0] == ("GET", "/v1/agents/a/pull-requests/7", None)
    assert client.requests[1] == ("GET", "/v1/agents/a/issues/8", None)


@pytest.mark.anyio("asyncio")
async def test_direct_delivery_audit_uses_operator_report_endpoint():
    client = RecordingPBXClient(
        {"/v1/agents/operator-web/reports": {"report_id": "report-1"}}
    )
    target = DeliveryTarget(
        agent_id="a",
        metadata={"project": "necronomicon"},
    )

    result = await client.record_delivery_audit(
        target=target,
        message="/status",
        delivery={"tmux_pane_id": "%1", "requested": "auto"},
    )

    assert result.ok is True
    assert client.requests[0][0] == "POST"
    assert client.requests[0][1] == "/v1/agents/operator-web/reports"
    assert client.requests[0][2]["status"] == "sent"
    assert client.requests[0][2]["metadata"]["target_agent_id"] == "a"
    assert client.requests[0][2]["metadata"]["delivery"]["tmux_pane_id"] == "%1"
