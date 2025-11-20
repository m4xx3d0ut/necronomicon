from __future__ import annotations

import asyncio
import json
import os
from typing import Any, Sequence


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
