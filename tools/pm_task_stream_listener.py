#!/usr/bin/env python3
"""
Simple SSE listener for task registry events.

Usage:
  python tools/pm_task_stream_listener.py --url http://localhost:8800/api/task_registry/stream
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from typing import AsyncIterator

import httpx


async def sse_lines(client: httpx.AsyncClient, url: str) -> AsyncIterator[str]:
    async with client.stream("GET", url, timeout=None) as resp:
        resp.raise_for_status()
        async for line in resp.aiter_lines():
            if line is None:
                continue
            yield line.strip()


async def main() -> None:
    parser = argparse.ArgumentParser(description="Listen to task registry SSE events")
    parser.add_argument(
        "--url",
        default="http://localhost:8800/api/task_registry/stream",
        help="SSE endpoint URL",
    )
    args = parser.parse_args()

    async with httpx.AsyncClient(timeout=None) as client:
        print(f"# Listening on {args.url}", file=sys.stderr)
        async for line in sse_lines(client, args.url):
            if not line:
                continue
            if line.startswith("data:"):
                try:
                    payload = json.loads(line[len("data:") :].strip())
                except Exception:
                    payload = {"raw": line}
                print(json.dumps(payload, ensure_ascii=False))
            elif line.startswith(":"):
                # comment / keep-alive
                continue


if __name__ == "__main__":
    asyncio.run(main())
