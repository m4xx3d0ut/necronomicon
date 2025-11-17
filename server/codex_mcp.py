from __future__ import annotations

import asyncio
import base64
import os
import shlex
from typing import Optional

try:  # Optional dependency; only required when FEATURE_CODEX_MCP is on
    from agents.mcp import MCPServerStdio, MCPServerStdioParams
except Exception:  # pragma: no cover - fallback for environments without agents.mcp
    MCPServerStdio = None  # type: ignore
    MCPServerStdioParams = None  # type: ignore

_SERVER: MCPServerStdio | None = None
_SERVER_LOCK = asyncio.Lock()


def _env_flag(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def build_managed_config_base64() -> Optional[str]:
    """Return a base64-encoded Codex config with sandbox + approval settings.

    The format matches the SDK docs so operators can control edit/network permissions
    without hand-writing TOML. If CODEX_MCP_CONFIG_BASE64 is set we return it verbatim.
    """

    explicit = os.getenv("CODEX_MCP_CONFIG_BASE64")
    if explicit:
        value = explicit.strip()
        return value or None

    sandbox = (os.getenv("CODEX_MCP_SANDBOX") or "workspace-write").strip()
    approval = (os.getenv("CODEX_MCP_APPROVAL_POLICY") or "on-request").strip()
    allow_network = _env_flag("CODEX_MCP_ALLOW_NETWORK")
    edit_mode = (os.getenv("CODEX_MCP_EDIT_PERMISSIONS") or "tracked").strip()

    lines: list[str] = [
        "[codex]",
        f'approval_policy = "{approval}"',
        f'sandbox_mode = "{sandbox}"',
    ]

    section = f"[sandbox_{sandbox.replace('-', '_')}]"
    lines.append(section)
    lines.append(f"network_access = {'true' if allow_network else 'false'}")
    if edit_mode:
        lines.append(f'edit_permissions = "{edit_mode}"')

    payload = "\n".join(lines) + "\n"
    return base64.b64encode(payload.encode("utf-8")).decode("ascii")


def _build_stdio_params() -> MCPServerStdioParams:
    if MCPServerStdioParams is None:
        raise ImportError(
            "agents.mcp is not installed; set FEATURE_CODEX_MCP=0 or install agents-mcp"
        )
    command = (os.getenv("CODEX_MCP_CMD") or "codex").strip() or "codex"
    args_value = os.getenv("CODEX_MCP_ARGS")
    args = shlex.split(args_value) if args_value else ["mcp"]
    flag_value = os.getenv("CODEX_MCP_FLAGS")
    extra_flags = shlex.split(flag_value) if flag_value else []

    managed_config = build_managed_config_base64()
    env = dict(os.environ)
    if managed_config:
        env["CODEX_CONFIG_TOML_BASE64"] = managed_config

    repo_root = os.getenv("REPO_ROOT") or os.getcwd()
    env.setdefault("REPO_ROOT", repo_root)

    return MCPServerStdioParams(
        command=command,
        args=args + extra_flags,
        env=env,
    )


async def _ensure_server() -> MCPServerStdio:
    global _SERVER
    if MCPServerStdio is None:
        raise ImportError(
            "agents.mcp is not installed; set FEATURE_CODEX_MCP=0 or install agents-mcp"
        )
    async with _SERVER_LOCK:
        if _SERVER is None:
            params = _build_stdio_params()
            server = MCPServerStdio(
                params,
                cache_tools_list=True,
                name="codex-mcp",
                client_session_timeout_seconds=10,
            )
            await server.connect()
            _SERVER = server
    assert _SERVER is not None
    return _SERVER


async def get_codex_mcp_server() -> MCPServerStdio:
    """Return the singleton Codex MCP server instance (connects on demand)."""

    return await _ensure_server()


async def shutdown_codex_mcp_server() -> None:
    global _SERVER
    async with _SERVER_LOCK:
        if _SERVER is not None:
            await _SERVER.cleanup()
            _SERVER = None
