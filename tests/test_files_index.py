import sys
import types

if "agents.mcp" not in sys.modules:
    agents_pkg = types.ModuleType("agents")
    agents_pkg.__path__ = []
    mcp_mod = types.ModuleType("agents.mcp")

    class _DummyMCP:
        def __init__(self, params, **_):
            self.params = params

        async def connect(self):
            return None

        async def cleanup(self):
            return None

    class _DummyParams:
        def __init__(self, command, args, env):
            self.command = command
            self.args = args
            self.env = env

    mcp_mod.MCPServerStdio = _DummyMCP
    mcp_mod.MCPServerStdioParams = _DummyParams
    sys.modules["agents"] = agents_pkg
    sys.modules["agents.mcp"] = mcp_mod

import httpx
import pytest

from server.app import app
from server.workspaces import link_repo_into_workspace


@pytest.mark.anyio("asyncio")
async def test_files_index_endpoint_returns_paths():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as ac:
        resp = await ac.get("/ui/files/index", params={"base": "."})
    assert resp.status_code == 200
    data = resp.json()
    assert data["alias"]
    assert data["label"]
    assert isinstance(data["files"], list) and data["files"]
    assert any(name.endswith("README.md") for name in data["files"])
    assert "mount_path" in data


def test_link_repo_into_workspace_creates_symlink(tmp_path):
    workspace = tmp_path / "pm-workspace"
    workspace.mkdir()
    repo = tmp_path / "repo"
    repo.mkdir()
    link = link_repo_into_workspace(workspace, repo, alias="demo-project")
    assert link.exists()
    assert link.resolve() == repo.resolve()
    # Re-linking the same repo should reuse the symlink
    second = link_repo_into_workspace(workspace, repo, alias="demo-project")
    assert second == link
    assert second.resolve() == repo.resolve()
