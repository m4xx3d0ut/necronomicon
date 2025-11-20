import pytest

from server import app as appmod
from server.codex_cli import CodexCLIError


@pytest.mark.anyio("asyncio")
async def test_codex_mcp_list_summary_parses_json(monkeypatch):
    async def fake_list():  # type: ignore[override]
        return [
            {
                "name": "task_registry",
                "enabled": True,
                "command": "python3 tools/task_registry_mcp_server.py",
            }
        ]

    monkeypatch.setattr(appmod, "codex_mcp_list_entries", fake_list)
    summary = await appmod._codex_mcp_list_summary()
    assert "task_registry" in summary
    assert "enabled" in summary


@pytest.mark.anyio("asyncio")
async def test_codex_mcp_list_summary_handles_failure(monkeypatch):
    async def fake_list():  # type: ignore[override]
        raise CodexCLIError("fail boom")

    monkeypatch.setattr(appmod, "codex_mcp_list_entries", fake_list)
    summary = await appmod._codex_mcp_list_summary()
    assert "fail" in summary
    assert "boom" in summary
