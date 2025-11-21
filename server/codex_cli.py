from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path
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


def _golden_mcp_config_flags() -> list[str]:
    """Inline MCP config so `codex mcp list` sees the task_registry server.

    Mirrors the golden config used by the adapter so backend probes behave the
    same as manual CLI runs.
    """

    repo_root = Path(os.getenv("REPO_ROOT", REPO_ROOT)).resolve()
    workspace = str(repo_root)
    python_bin = (os.getenv("PYTHON_BIN") or sys.executable or "python").strip()
    server_path = (repo_root / "tools" / "task_registry_mcp_server.py").resolve()
    api_base = os.getenv("TASK_REGISTRY_API_BASE", "http://localhost:8800").strip()
    log_default = repo_root / "var" / "logs" / "task_registry_mcp.log"
    log_path = Path(os.getenv("TASK_REGISTRY_MCP_LOG", str(log_default))).resolve()

    flags = [
        "-c",
        'model="gpt-5-codex"',
        "-c",
        'model_reasoning_effort="medium"',
        "-c",
        f'projects."{workspace}".trust_level="trusted"',
        "-c",
        f'projects."{workspace}".network_access=true',
        "-c",
        f'mcp_servers.task_registry.command="{python_bin}"',
        "-c",
        f'mcp_servers.task_registry.args=["{server_path}"]',
        "-c",
        f'mcp_servers.task_registry.cwd="{repo_root}"',
        "-c",
        "mcp_servers.task_registry.startup_timeout_sec=30",
        "-c",
        f'mcp_servers.task_registry.env.TASK_REGISTRY_API_BASE="{api_base}"',
        "-c",
        'mcp_servers.task_registry.env.TASK_REGISTRY_MCP_DEBUG="1"',
        "-c",
        'mcp_servers.task_registry.env.TASK_REGISTRY_MCP_RAW="1"',
        "-c",
        f'mcp_servers.task_registry.env.TASK_REGISTRY_MCP_LOG="{log_path}"',
    ]
    sandbox = os.getenv("CODEX_MCP_SANDBOX")
    if sandbox:
        flags = ["--sandbox", sandbox] + flags
    return flags


async def codex_mcp_list_entries() -> list[dict[str, Any]]:
    """Return the parsed `codex mcp list --json` entries.

    Raises CodexCLIError with a human-friendly description on failure.
    """

    codex_bin = (os.getenv("CODEX_BIN") or "codex").strip() or "codex"
    cmd = [codex_bin, "mcp", "list", "--json"]
    cmd.extend(_golden_mcp_config_flags())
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
