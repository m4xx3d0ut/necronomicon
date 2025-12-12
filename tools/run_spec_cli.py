"""CLI helper to load a Run Spec file without using the UI.

Typical usage:
    python tools/run_spec_cli.py tests/specs/run_spec_agent.md --dispatch
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path
from typing import Any

sys.path.append(str(Path(__file__).resolve().parent.parent))

from tools.env_loader import load_dotenv  # noqa: E402

load_dotenv()

from server.codex_cli import codex_mcp_list_entries  # type: ignore  # noqa: E402
from server.db import clear_tasks, list_tasks, set_setting  # type: ignore  # noqa: E402
from server.pm_orchestrator import (  # type: ignore  # noqa: E402
    dispatch_ready_tasks,
    start_from_markdown,
)


async def _print_enqueue(
    room: str, message: str, *, role: str | None = None, **_: Any
) -> None:
    prefix = f"[{room}]"
    if role:
        prefix += f"({role})"
    print(f"{prefix} {message}")


async def run_spec(
    path: Path, room: str, *, clear: bool, activate: bool, dispatch: bool
) -> None:
    text = path.read_text(encoding="utf-8")
    if clear:
        clear_tasks(room)
    created_agents = await start_from_markdown(room, str(path), text, activate=activate)
    if created_agents:
        print(f"Created dev agents: {', '.join(a['room'] for a in created_agents)}")
    if dispatch:
        ready = True
        try:
            await codex_mcp_list_entries()
        except Exception as exc:
            ready = False
            print(f"MCP precheck failed; skipping dispatch: {exc}")
        if ready:
            dispatched = await dispatch_ready_tasks(_print_enqueue, room)
            print(f"Dispatched {len(dispatched)} task(s)")
        else:
            print(
                "Set CODEX_BIN or start codex-local adapter, then rerun with --dispatch"
            )
    tasks = [dict(t) for t in list_tasks(room)]
    print(f"Tasks in room '{room}':")
    for t in tasks:
        target = t.get("target_room") or "dev"
        print(
            f"  id={t['id']} status={t['status']} target={target} "
            f"title={t['title']}"
        )
    # Clear active task hint when not activated
    if not activate:
        set_setting(room, "pm_active_task", "")


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Spec CLI (no UI)")
    parser.add_argument(
        "spec",
        type=Path,
        help="Path to Run Spec markdown (e.g., tests/specs/run_spec_agent.md)",
    )
    parser.add_argument("--room", default="pm", help="PM room (default: pm)")
    parser.add_argument(
        "--no-activate",
        action="store_true",
        help="Do not mark PM orchestrator active (just load tasks)",
    )
    parser.add_argument(
        "--dispatch",
        action="store_true",
        help="Immediately dispatch ready tasks (prints messages instead of SSE)",
    )
    parser.add_argument(
        "--clear",
        action="store_true",
        help="Clear existing tasks for the room before loading",
    )
    args = parser.parse_args()
    if not args.spec.exists():
        parser.error(f"Spec file not found: {args.spec}")
    asyncio.run(
        run_spec(
            args.spec,
            args.room,
            clear=args.clear,
            activate=not args.no_activate,
            dispatch=args.dispatch,
        )
    )


if __name__ == "__main__":
    main()
