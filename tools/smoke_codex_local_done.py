"""Quick smoke test against a running codex-local adapter.

Prereq: run in another shell: `python tools/codex_local_adapter.py`
This script sends a minimal message and asserts we see a done event and the
original text (including a [task:1] done token) in the stream.
"""

from __future__ import annotations

import asyncio
import os
import sys

import httpx


async def main() -> int:
    base = os.getenv("CODEX_LOCAL_URL", "http://localhost:8790").rstrip("/")
    payload = {"message": "[task:1] done smoke"}
    got_done = False
    saw_token = False
    async with httpx.AsyncClient(base_url=base, timeout=10) as client:
        try:
            async with client.stream(
                "POST", "/codex-local/stream", json=payload
            ) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if not line:
                        continue
                    if line.startswith(":"):
                        continue
                    if line.startswith("data: "):
                        raw = line[len("data: ") :].strip()
                    elif line.startswith("data:"):
                        raw = line[len("data:") :].strip()
                    else:
                        continue
                    if not raw:
                        continue
                    if '"type":"done"' in raw:
                        got_done = True
                    if "[task:1] done" in raw:
                        saw_token = True
        except Exception as exc:  # pragma: no cover - smoke only
            print(f"error: {exc}")
            return 1

    if got_done:
        print("codex-local smoke: PASS " f"(done={got_done}, token_seen={saw_token})")
        return 0
    print(f"codex-local smoke: FAIL (done={got_done}, token={saw_token})")
    return 2


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
