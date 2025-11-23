import asyncio
import time

import httpx
import pytest

from server.mcp.task_registry import TaskRegistryAPI, TaskRegistryMCPHandler
from server.task_registry_stream import TaskRegistryStreamSubscriber


@pytest.fixture(autouse=True)
def disable_task_stream(monkeypatch):
    monkeypatch.setenv("TASK_REGISTRY_STREAM_ENABLED", "0")


class DummyAPI(TaskRegistryAPI):
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []

    def assign_task(self, payload):
        self.calls.append(("assign", payload))
        return {"task": {"task_id": payload["task_id"], "state": "in_progress"}}

    def dev_update(self, payload):
        self.calls.append(("update", payload))
        return {"task": {"task_id": payload["task_id"], "state": payload["status"]}}

    def confirm_task(self, payload):
        self.calls.append(("confirm", payload))
        return {"task": {"task_id": payload["task_id"], "state": payload["decision"]}}

    def copy_from_dev(self, payload):  # type: ignore[override]
        self.calls.append(("copy", payload))
        return {
            "copied": "file",
            "source": payload["source_path"],
            "destination": payload["dest_path"],
        }

    def get_task_state(self, payload):  # type: ignore[override]
        self.calls.append(("get_state", payload))
        return {"task": {"task_id": payload["task_id"], "state": "in_progress"}}

    def heartbeat(self, payload):  # type: ignore[override]
        self.calls.append(("heartbeat", payload))
        return {
            "task": {"task_id": payload["task_id"], "state": "in_progress"},
            "resume": {
                "last_seq": 5,
                "last_update_ts": "2025-01-02T03:04:05Z",
                "state": "in_progress",
                "server_time": "2025-01-02T03:04:06Z",
            },
        }

    def health(self):  # type: ignore[override]
        self.calls.append(("health", {}))
        return {"status": "ok"}


def test_tool_definitions_include_expected_names():
    handler = TaskRegistryMCPHandler(DummyAPI())
    names = {t["name"] for t in handler.tool_definitions()}
    assert {
        "pm_assign_task",
        "dev_task_update",
        "pm_confirm_task",
        "task_registry_health",
        "task_heartbeat",
    }.issubset(names)


def test_call_assign_tool_invokes_api():
    api = DummyAPI()
    handler = TaskRegistryMCPHandler(api)
    result = asyncio.run(
        handler.call_tool_async(
            "pm_assign_task",
            {
                "task_id": "task:9",
                "dev_agent_id": "dev",
                "instructions": "touch file",
                "summary": "Test",
            },
        )
    )
    assert not result.is_error
    assert any(name == "assign" for name, _payload in api.calls)
    assert "task:9" in result.content[0]["text"]


def test_dev_update_missing_fields_returns_error():
    handler = TaskRegistryMCPHandler(DummyAPI())
    result = handler.call_tool("dev_task_update", {"task_id": "task:3"})
    assert result.is_error
    assert "Missing required" in result.content[0]["text"]


def test_confirm_tool_success():
    api = DummyAPI()
    handler = TaskRegistryMCPHandler(api)
    result = asyncio.run(
        handler.call_tool_async(
            "pm_confirm_task",
            {"task_id": "task:1", "decision": "accepted", "notes": "Looks good"},
        )
    )
    assert not result.is_error
    assert api.calls[-1][0] == "confirm"


def test_copy_tool_calls_api():
    api = DummyAPI()
    handler = TaskRegistryMCPHandler(api)
    result = asyncio.run(
        handler.call_tool_async(
            "pm_copy_from_dev",
            {
                "dev_room": "dev0",
                "source_path": "dist",
                "dest_path": "staging/dist",
                "overwrite": True,
            },
        )
    )
    assert not result.is_error
    assert api.calls[-1] == (
        "copy",
        {
            "dev_room": "dev0",
            "source_path": "dist",
            "dest_path": "staging/dist",
            "overwrite": True,
        },
    )


def test_copy_tool_normalizes_repo_prefix():
    api = DummyAPI()
    handler = TaskRegistryMCPHandler(api)
    asyncio.run(
        handler.call_tool_async(
            "pm_copy_from_dev",
            {
                "dev_room": "dev0",
                "source_path": "repos/run-spec-agent-test/README.md",
                "dest_path": "review/task:1/README.md",
            },
        )
    )
    assert api.calls[-1][1]["source_path"] == "README.md"


def test_health_tool_calls_api():
    api = DummyAPI()
    handler = TaskRegistryMCPHandler(api)
    result = asyncio.run(handler.call_tool_async("task_registry_health", {}))
    assert not result.is_error
    assert api.calls[-1][0] == "health"
    assert "health" in result.content[0]["text"]


def test_heartbeat_tool_calls_api():
    api = DummyAPI()
    handler = TaskRegistryMCPHandler(api)
    result = asyncio.run(
        handler.call_tool_async("task_heartbeat", {"task_id": "task:1"})
    )
    assert not result.is_error
    assert api.calls[-1][0] == "heartbeat"
    assert "last_seq=5" in result.content[0]["text"]


def test_http_errors_are_reported():
    class FailingAPI(DummyAPI):
        def dev_update(self, payload):  # type: ignore[override]
            raise httpx.RequestError("boom", request=None)

    handler = TaskRegistryMCPHandler(FailingAPI())
    result = asyncio.run(
        handler.call_tool_async(
            "dev_task_update",
            {"task_id": "task:1", "status": "in_progress", "summary": "ping"},
        )
    )
    assert result.is_error
    assert "HTTP error" in result.content[0]["text"]


def test_copy_tool_reports_server_error():
    class FailingAPI(DummyAPI):
        def copy_from_dev(self, payload):  # type: ignore[override]
            resp = httpx.Response(
                status_code=404, json={"error": "source missing"}, request=None
            )
            raise httpx.HTTPStatusError("missing", request=None, response=resp)

    handler = TaskRegistryMCPHandler(FailingAPI())
    result = asyncio.run(
        handler.call_tool_async(
            "pm_copy_from_dev",
            {
                "dev_room": "dev0",
                "source_path": "README.md",
                "dest_path": "review/task:1/README.md",
            },
        )
    )
    assert result.is_error
    assert "source missing" in result.content[0]["text"]


def test_task_wait_for_state_stream_short_circuits_poll(monkeypatch):
    monkeypatch.setenv("TASK_REGISTRY_STREAM_ENABLED", "1")

    def handler(request):
        body = (
            b"event: task\n"
            b'data: {"type":"task_registry","event":"updated",'
            b'"task":{"task_id":"task:99","state":"ready_for_review"}}\n\n'
        )
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=body,
        )

    transport = httpx.MockTransport(handler)

    class CountingAPI(DummyAPI):
        def __init__(self):
            super().__init__()
            self.state_calls = 0

        def get_task_state(self, payload):  # type: ignore[override]
            self.state_calls += 1
            return {"task": {"task_id": payload["task_id"], "state": "in_progress"}}

    subscriber = TaskRegistryStreamSubscriber(
        stream_url="http://test/api/task_registry/stream",
        client_factory=lambda: httpx.AsyncClient(
            transport=transport,
            timeout=httpx.Timeout(connect=0.5, read=None, write=None, pool=None),
        ),
        enabled=True,
        log=lambda _msg: None,
    )
    api = CountingAPI()
    handler = TaskRegistryMCPHandler(api, stream=subscriber)
    result = asyncio.run(
        handler.call_tool_async(
            "task_wait_for_state",
            {
                "task_id": "task:99",
                "states": ["ready_for_review"],
                "timeout_seconds": 2,
            },
        )
    )
    assert not result.is_error
    assert "ready_for_review" in result.content[0]["text"]
    assert api.state_calls == 0


def test_task_wait_for_state_reaches_target():
    class SeqAPI(DummyAPI):
        def __init__(self):
            super().__init__()
            self.states = ["in_progress", "ready_for_review"]
            self.calls_state = 0

        def get_task_state(self, payload):  # type: ignore[override]
            state = self.states[min(self.calls_state, len(self.states) - 1)]
            self.calls_state += 1
            return {"task": {"task_id": payload["task_id"], "state": state}}

    handler = TaskRegistryMCPHandler(SeqAPI())
    result = asyncio.run(
        handler.call_tool_async(
            "task_wait_for_state",
            {
                "task_id": "task:7",
                "states": ["ready_for_review"],
                "interval_seconds": 0.01,
            },
        )
    )
    assert not result.is_error
    assert "ready_for_review" in result.content[0]["text"]


def test_task_wait_for_state_timeout():
    class StaticAPI(DummyAPI):
        def get_task_state(self, payload):  # type: ignore[override]
            return {"task": {"task_id": payload["task_id"], "state": "in_progress"}}

    handler = TaskRegistryMCPHandler(StaticAPI())
    result = asyncio.run(
        handler.call_tool_async(
            "task_wait_for_state",
            {
                "task_id": "task:8",
                "states": ["done"],
                "timeout_seconds": 0.05,
                "interval_seconds": 0.01,
            },
        )
    )
    assert result.is_error
    assert "timeout" in result.content[0]["text"]


def test_tool_timeout_does_not_hang():
    class SlowAPI(DummyAPI):
        def dev_update(self, payload):  # type: ignore[override]
            time.sleep(0.2)
            return super().dev_update(payload)

    api = SlowAPI()
    handler = TaskRegistryMCPHandler(api, call_timeout=0.05)
    result = asyncio.run(
        handler.call_tool_async(
            "dev_task_update",
            {"task_id": "task:4", "status": "in_progress", "summary": "slow"},
        )
    )
    assert result.is_error
    assert "timed out" in result.content[0]["text"]
