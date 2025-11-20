"""CLI smoke test for the codex-local FastAPI adapter.

Usage:
  CODEX_LOCAL_URL=http://localhost:8790 \
  CODEX_SMOKE_MESSAGE="status" \
  python tools/smoke_codex_local.py
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os

import httpx

from server.mcp.task_registry import TaskRegistryAPI


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--url",
        default=os.getenv("CODEX_LOCAL_URL", "http://localhost:8790"),
    )
    parser.add_argument("--message", default=os.getenv("CODEX_SMOKE_MESSAGE", "status"))
    parser.add_argument("--workspace", default=os.getenv("CODEX_SMOKE_WORKSPACE", "."))
    parser.add_argument("--thread-id", default=os.getenv("CODEX_SMOKE_THREAD_ID", None))
    parser.add_argument(
        "--mode",
        choices=["stream", "mcp-health"],
        default=os.getenv("CODEX_SMOKE_MODE", "stream"),
    )
    parser.add_argument(
        "--backend-url",
        default=os.getenv("CODEX_SMOKE_BACKEND_URL", "http://localhost:8800"),
    )
    args = parser.parse_args()

    if args.mode == "mcp-health":
        api = TaskRegistryAPI(base_url=args.backend_url)
        data = api.health()
        print(f"task_registry_health -> {data.get('status')}")
        return

    payload = {
        "message": args.message,
        "workspace": args.workspace,
    }
    if args.thread_id:
        payload["threadId"] = args.thread_id

    async with httpx.AsyncClient(timeout=None) as client:
        async with client.stream(
            "POST", f"{args.url}/codex-local/stream", json=payload
        ) as resp:
            resp.raise_for_status()
            print(f"connected: {resp.status_code}")
            async for line in resp.aiter_lines():
                if not line:
                    continue
                if not line.startswith("data: "):
                    continue
                raw = line[len("data: ") :]
                try:
                    event = json.loads(raw)
                except json.JSONDecodeError:
                    print(f"[raw] {raw}")
                    continue

                etype = event.get("type")
                if etype == "thread":
                    print(f"[thread] {event.get('threadId')}")
                elif etype == "agent_message":
                    print(f"[agent] {event.get('text')}")
                elif etype == "reasoning":
                    print(f"[reason] {event.get('text')}")
                elif etype == "command_execution":
                    cmd = event.get("command")
                    status = event.get("status")
                    out = event.get("output", "")
                    print(f"[cmd] {cmd} -> {status}\n{out}")
                elif etype == "usage":
                    print(f"[usage] {event.get('usage')}")
                elif etype == "error":
                    print(f"[error] {event.get('text')}")
                elif etype == "done":
                    done_thread = event.get("threadId")
                    exit_code = event.get("exitCode")
                    print(f"[done] thread={done_thread} exit={exit_code}")
                else:
                    print(f"[evt] {event}")


if __name__ == "__main__":
    asyncio.run(main())
