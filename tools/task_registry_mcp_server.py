#!/usr/bin/env python3
"""Expose task registry tools over the Model Context Protocol (STDIO transport)."""

from __future__ import annotations

import argparse
import sys

from server.mcp.task_registry import TaskRegistryAPI, run_stdio_server


def main() -> None:
    parser = argparse.ArgumentParser(
        description="MCP STDIO server for task registry tools"
    )
    parser.add_argument(
        "--health",
        action="store_true",
        help="Run a quick health check and exit (non-zero on failure).",
    )
    args = parser.parse_args()
    if args.health:
        api = TaskRegistryAPI()
        try:
            data = api.health()
            status = (data or {}).get("status", "unknown")
            print(f"task_registry health: {status}")
            sys.exit(0 if status == "ok" else 1)
        except Exception as exc:  # pragma: no cover - best-effort cash
            print(f"task_registry health: error {exc}", file=sys.stderr)
            sys.exit(1)

    run_stdio_server()


if __name__ == "__main__":
    main()
