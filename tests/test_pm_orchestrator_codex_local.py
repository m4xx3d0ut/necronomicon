import json

import pytest


@pytest.mark.anyio("asyncio")
async def test_codex_local_pm_extract_tasks(monkeypatch):
    # Use codex-local for PM planning
    monkeypatch.setenv("FEATURE_CODEX_PM", "1")
    monkeypatch.setenv("PROVIDER", "codex-local")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    class DummyLocalClient:
        async def stream_chat(self, **kwargs):
            payload = {"tasks": [{"title": "Gamma", "detail": "Do gamma"}]}
            yield {"type": "agent_message", "text": json.dumps(payload)}
            yield {"type": "done"}

        async def aclose(self):
            return None

    # Ensure the orchestrator picks codex-local path
    monkeypatch.setattr(
        "server.codex_client.get_codex_local_client", lambda: DummyLocalClient()
    )

    from server.pm_orchestrator import extract_tasks_from_markdown

    tasks, schema = await extract_tasks_from_markdown("# Spec\n- work", room="pm_local")
    assert schema == "legacy"
    assert tasks and isinstance(tasks, list)
    assert tasks[0]["title"] == "Gamma"
    assert tasks[0]["detail"].lower().startswith("do gamma")
