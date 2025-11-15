#!/usr/bin/env python3
"""Fire a single request at the Codex adapter SSE endpoint for diagnostics."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import datetime, timezone
from typing import Any, Dict

import httpx


def now() -> str:
    return datetime.now(timezone.utc).strftime("%H:%M:%S.%fZ")


def pretty(event: Dict[str, Any]) -> str:
    parts = [f"type={event.get('type')!s}"]
    if "text" in event and event["text"]:
        parts.append(f"text={event['text']!r}")
    if "threadId" in event and event["threadId"]:
        parts.append(f"threadId={event['threadId']}")
    if "usage" in event and event["usage"]:
        parts.append(f"usage={event['usage']}")
    if "error" in event and event["error"]:
        parts.append(f"error={event['error']}")
    return " ".join(parts)


async def bench(args: argparse.Namespace) -> int:
    payload: Dict[str, Any] = {
        "message": args.message,
    }
    if args.workspace:
        payload["workspace"] = args.workspace
    if args.thread_id:
        payload["threadId"] = args.thread_id
    options: Dict[str, Any] = {}
    if args.model:
        options["model"] = args.model
    if args.sandbox_mode:
        options["sandboxMode"] = args.sandbox_mode
    if args.approval_policy:
        options["approvalPolicy"] = args.approval_policy
    if options:
        payload["options"] = options

    url = args.url.rstrip("/") + "/codex/message/stream"
    print(f"[{now()}] POST {url}")
    print(json.dumps(payload, indent=2))

    async with httpx.AsyncClient(timeout=None) as client:
        try:
            async with client.stream("POST", url, json=payload) as resp:
                print(f"[{now()}] HTTP {resp.status_code}")
                if resp.status_code != 200:
                    text = await resp.aread()
                    sys.stderr.write(text.decode(errors="ignore"))
                    return 1
                async for line in resp.aiter_lines():
                    if not line:
                        continue
                    if not line.startswith("data:"):
                        continue
                    raw = line[len("data:") :].strip()
                    if not raw:
                        continue
                    try:
                        event = json.loads(raw)
                    except json.JSONDecodeError:
                        print(f"[{now()}] data={raw}")
                        continue
                    print(f"[{now()}] {pretty(event)}")
        except httpx.HTTPError as exc:  # pragma: no cover
            print(f"[{now()}] request failed: {exc}")
            return 1
    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Send a single message to the local Codex adapter and dump SSE events."
        ),
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "--url",
        default="http://localhost:8787",
        help="Base URL of the adapter",
    )
    parser.add_argument(
        "--workspace",
        default="local_pm_workdirs/default",
        help="Working directory to include in the payload",
    )
    parser.add_argument(
        "--message",
        default="status",
        help="Prompt/message to send",
    )
    parser.add_argument("--thread-id", help="Existing threadId to resume", default=None)
    parser.add_argument("--model", help="Override model for this turn", default=None)
    parser.add_argument(
        "--sandbox-mode",
        help="Sandbox mode (read-only/workspace-write/danger-full-access)",
        default=None,
    )
    parser.add_argument(
        "--approval-policy",
        help="Approval policy (never/on-request/on-failure/untrusted)",
        default=None,
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    return asyncio.run(bench(args))


if __name__ == "__main__":
    raise SystemExit(main())
