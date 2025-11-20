from __future__ import annotations

import asyncio
import json
import os
from typing import Any, Sequence

from .fs import REPO_ROOT


class CodexCLIError(RuntimeError):
    """Raised when running a Codex CLI helper command fails."""


async def _run_subprocess_capture(
    cmd: Sequence[str], *, cwd: str | None = None
) -> tuple[int, bytes, bytes]:
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd=cwd,
    )
    stdout, stderr = await proc.communicate()
    return proc.returncode, stdout, stderr


async def codex_mcp_list_entries() -> list[dict[str, Any]]:
    """Return the parsed `codex mcp list --json` entries.

    Raises CodexCLIError with a human-friendly description on failure.
    """

    codex_bin = (os.getenv("CODEX_BIN") or "codex").strip() or "codex"
    cmd = [codex_bin, "mcp", "list", "--json"]
    cwd = os.getenv("REPO_ROOT") or os.getcwd()
    try:
        code, stdout, stderr = await _run_subprocess_capture(cmd, cwd=cwd)
    except FileNotFoundError as exc:  # pragma: no cover - depends on host env
        raise CodexCLIError(f"codex binary not found: {codex_bin}") from exc
    except Exception as exc:  # pragma: no cover - defensive safeguard
        joined = " ".join(cmd)
        raise CodexCLIError(f"Failed to run `{joined}`: {exc}") from exc

    if code != 0:
        detail = (stderr or stdout or b"").decode("utf-8", "ignore").strip()
        detail = detail or "no output"
        raise CodexCLIError(f"`codex mcp list` failed ({code}): {detail}")

    text = stdout.decode("utf-8", "ignore").strip()
    if not text:
        return []
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        raise CodexCLIError(f"`codex mcp list` output:\n{text}")
    if not isinstance(data, list):
        return []
    return [entry for entry in data if isinstance(entry, dict)]


async def task_registry_tools_list() -> list[str]:
    """Return tool names from the task_registry MCP server via stdio tools/list.

    This spins up the stdio MCP server (same as Codex would) and sends a
    single JSON-RPC `tools/list` request. It is intentionally lightweight and
    avoids the Codex CLI so we can run it even when the CLI is unavailable.
    """

    import sys

    python_bin = sys.executable or "python"
    server_path = REPO_ROOT / "tools" / "task_registry_mcp_server.py"
    if not server_path.exists():
        raise CodexCLIError(f"MCP server not found at {server_path}")

    payload = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    body = json.dumps(payload, separators=(",", ":"))
    header = f"Content-Length: {len(body)}\\r\\n\\r\\n"
    message = (header + body).encode("utf-8")

    env = os.environ.copy()
    env.setdefault("TASK_REGISTRY_API_BASE", "http://localhost:8800")
    env.setdefault("PYTHONPATH", str(REPO_ROOT))

    err: Exception | None = None
    try:
        proc = await asyncio.create_subprocess_exec(
            python_bin,
            str(server_path),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=str(REPO_ROOT),
            env=env,
        )
        stdout, stderr = await proc.communicate(message)
        if proc.returncode not in (0, None):
            detail = (stderr or stdout or b"").decode("utf-8", "ignore").strip()
            raise CodexCLIError(
                f"task_registry MCP tools/list failed ({proc.returncode}): {detail}"
            )

        raw = stdout.decode("utf-8", "ignore")
        if "\r\n\r\n" in raw:
            header_block, content = raw.split("\r\n\r\n", 1)
        elif "\n\n" in raw:
            header_block, content = raw.split("\n\n", 1)
        else:
            header_block, content = "", raw
        length = None
        for line in header_block.splitlines():
            if line.lower().startswith("content-length:"):
                try:
                    length = int(line.split(":", 1)[1].strip())
                except Exception:
                    pass
                break
        if length is not None:
            content = content[:length]
        if not content.strip():
            raise CodexCLIError("Malformed MCP response: empty body")
        try:
            data = json.loads(content)
        except json.JSONDecodeError:
            raise CodexCLIError(f"Malformed MCP response body:\n{content}")
        tools = ((data or {}).get("result") or {}).get("tools") or []
        names = [t.get("name") for t in tools if isinstance(t, dict) and t.get("name")]
        if names:
            return names
        raise CodexCLIError("task_registry MCP tools/list returned no tools")
    except Exception as exc:  # pragma: no cover - diagnostic fallback
        err = exc

    # Fallback: use in-process definitions to avoid silent failures when stdio
    # parsing is brittle in some environments.
    try:
        from .mcp.task_registry import TaskRegistryMCPHandler

        names = [
            t.get("name")
            for t in TaskRegistryMCPHandler().tool_definitions()
            if isinstance(t, dict) and t.get("name")
        ]
        if names:
            return names
    except Exception:
        pass

    raise CodexCLIError(f"Failed to list task_registry tools: {err}")


async def task_registry_mcp_health() -> dict[str, Any]:
    """Run a tools/call health check via the MCP stdio server."""

    import sys

    python_bin = sys.executable or "python"
    server_path = REPO_ROOT / "tools" / "task_registry_mcp_server.py"
    if not server_path.exists():
        raise CodexCLIError(f"MCP server not found at {server_path}")

    env = os.environ.copy()
    env.setdefault("TASK_REGISTRY_API_BASE", "http://localhost:8800")
    env.setdefault("PYTHONPATH", str(REPO_ROOT))

    def _rpc(id_: int, method: str, params: dict[str, Any]) -> bytes:
        payload = {"jsonrpc": "2.0", "id": id_, "method": method, "params": params}
        body = json.dumps(payload, separators=(",", ":"))
        header = f"Content-Length: {len(body)}\\r\\n\\r\\n"
        return (header + body).encode("utf-8")

    messages = b"".join(
        [
            _rpc(1, "initialize", {"clientInfo": {"name": "codex-local"}}),
            _rpc(2, "tools/call", {"name": "task_registry.health", "arguments": {}}),
            _rpc(3, "shutdown", {}),
        ]
    )

    try:
        proc = await asyncio.create_subprocess_exec(
            python_bin,
            str(server_path),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=str(REPO_ROOT),
            env=env,
        )
        stdout, stderr = await proc.communicate(messages)
        if proc.returncode not in (0, None):
            detail = (stderr or stdout or b"").decode("utf-8", "ignore").strip()
            raise CodexCLIError(
                f"task_registry MCP health failed ({proc.returncode}): {detail}"
            )
        return {
            "stdout": stdout.decode("utf-8", "ignore"),
            "stderr": (stderr or b"").decode("utf-8", "ignore"),
        }
    except Exception as exc:
        raise CodexCLIError(f"task_registry MCP health failed: {exc}") from exc
