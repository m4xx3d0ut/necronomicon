import json
import os
import subprocess
import sys
from pathlib import Path

import httpx
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent


def _backend_alive(base: str) -> bool:
    try:
        resp = httpx.post(
            f"{base}/api/task_registry/mcp.health",
            timeout=3.0,
            follow_redirects=True,
        )
        return resp.status_code == 200 and resp.json().get("status") == "ok"
    except Exception:
        return False


@pytest.mark.anyio("asyncio")
async def test_task_registry_mcp_roundtrip():
    """
    Verify the task_registry MCP stdio server initializes, lists tools,
    and executes the health tool without auth/network errors.
    """

    api_base = os.getenv("TASK_REGISTRY_API_BASE", "http://0.0.0.0:8800")
    if not _backend_alive(api_base):
        pytest.skip("backend not running on TASK_REGISTRY_API_BASE")

    python_bin = sys.executable or "python"
    server_path = REPO_ROOT / "tools" / "task_registry_mcp_server.py"
    env = os.environ.copy()
    env.setdefault("TASK_REGISTRY_API_BASE", api_base)
    env.setdefault("PYTHONPATH", str(REPO_ROOT))

    def _rpc(idx: int, method: str, params: dict) -> bytes:
        payload = {"jsonrpc": "2.0", "id": idx, "method": method, "params": params}
        body = json.dumps(payload, separators=(",", ":"))
        header = f"Content-Length: {len(body)}\r\n\r\n"
        return (header + body).encode("utf-8")

    wire = b"".join(
        [
            _rpc(1, "initialize", {"clientInfo": {"name": "test_mcp"}}),
            _rpc(2, "tools/list", {}),
            _rpc(
                3,
                "tools/call",
                {"name": "task_registry_health", "arguments": {}},
            ),
            _rpc(4, "shutdown", {}),
        ]
    )

    proc = subprocess.Popen(
        [python_bin, str(server_path)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=str(REPO_ROOT),
        env=env,
    )
    stdout, stderr = proc.communicate(wire, timeout=10)

    assert proc.returncode == 0, stderr.decode("utf-8", "ignore")

    # Parse framed responses
    out = stdout.decode("utf-8", "ignore")
    messages = [m for m in out.split("Content-Length:") if m.strip()]
    assert len(messages) >= 3, f"expected initialize/list/health responses, got {out}"

    parsed = []
    for chunk in messages:
        if "\r\n\r\n" in chunk:
            _, body = chunk.split("\r\n\r\n", 1)
        else:
            # Fallback for \n\n separators
            _, body = chunk.split("\n\n", 1)
        parsed.append(json.loads(body))

    tools_msg = next(p for p in parsed if p.get("id") == 2)
    tools = ((tools_msg.get("result") or {}).get("tools")) or []
    tool_names = {t.get("name") for t in tools if isinstance(t, dict)}
    assert "task_registry_health" in tool_names

    health_msg = next(p for p in parsed if p.get("id") == 3)
    result = health_msg.get("result") or {}
    assert not result.get("isError", False), f"health returned error: {result}"
