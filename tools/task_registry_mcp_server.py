#!/usr/bin/env python3
"""Expose task registry tools over the Model Context Protocol (STDIO transport)."""

from __future__ import annotations

from server.mcp.task_registry import run_stdio_server


def main() -> None:
    run_stdio_server()


if __name__ == "__main__":
    main()
