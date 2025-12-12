#!/usr/bin/env python3
"""Expose task registry tools over the Model Context Protocol (STDIO transport)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


def main() -> None:
    # Keep helper imports inside main to avoid import-order lint issues while
    # still allowing absolute imports when executed as a script.
    root_dir = Path(__file__).resolve().parent.parent
    if str(root_dir) not in sys.path:
        sys.path.insert(0, str(root_dir))

    from env_loader import load_dotenv

    from server.mcp.task_registry import TaskRegistryAPI, run_stdio_server

    load_dotenv()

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
