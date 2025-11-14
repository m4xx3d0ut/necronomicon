import base64

from server import codex_mcp


def test_build_managed_config_default(monkeypatch):
    monkeypatch.delenv("CODEX_MCP_CONFIG_BASE64", raising=False)
    monkeypatch.delenv("CODEX_MCP_ALLOW_NETWORK", raising=False)
    config = codex_mcp.build_managed_config_base64()
    assert config is not None
    text = base64.b64decode(config).decode("utf-8")
    assert 'sandbox_mode = "workspace-write"' in text
    assert "network_access = false" in text


def test_build_managed_config_network_enabled(monkeypatch):
    monkeypatch.setenv("CODEX_MCP_ALLOW_NETWORK", "1")
    monkeypatch.setenv("CODEX_MCP_SANDBOX", "danger-full-access")
    config = codex_mcp.build_managed_config_base64()
    text = base64.b64decode(config).decode("utf-8")
    assert 'sandbox_mode = "danger-full-access"' in text
    assert "network_access = true" in text
