#!/usr/bin/env python3
"""Local smoke test for the Codex MCP bridge.

Sends a single chat message through the Python MCP client (stdio transport) and
prints streamed events. Useful to verify device-auth + codex mcp serve are
working without hitting the HTTP SDK path.

Usage:
  python tools/codex_mcp_smoke.py \
    --message "test test test, short response please" \
    --room smoke \
    --cwd .

Environment hints:
  FEATURE_CODEX_MCP=1 (optional; script sets it if unset)
  CODEX_HOME / CODEX_AUTH_JSON should point to your CLI auth (~/.codex/auth.json)
"""

from __future__ import annotations

import argparse
import asyncio
import os

from server.codex_sdk import CodexMCPClient


async def run_once(args: argparse.Namespace) -> int:
    # Ensure MCP path is enabled
    os.environ.setdefault("FEATURE_CODEX_MCP", "1")

    client = CodexMCPClient()
    task_id = await client.start_task(args.message, room=args.room, path=args.cwd)
    try:
        async for evt in client.stream_events(task_id):
            print(evt)
            if evt.get("type") == "done":
                break
    finally:
        await client.aclose()
    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Smoke test Codex MCP bridge")
    parser.add_argument(
        "--message",
        default="test test test, short response please",
        help="Message to send to Codex",
    )
    parser.add_argument(
        "--room",
        default="mcp_smoke",
        help="Room name used for session tracking",
    )
    parser.add_argument(
        "--cwd",
        default=None,
        help="Workspace/cwd for the Codex task (optional)",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    return asyncio.run(run_once(args))


if __name__ == "__main__":
    raise SystemExit(main())
