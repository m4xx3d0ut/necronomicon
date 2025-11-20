#!/usr/bin/env python3
"""Inspect structured task registry state from the CLI."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from server.task_registry import (  # noqa: E402
    configure_task_registry,
    get_task_registry,
)


def fmt_heading(title: str) -> str:
    bar = "=" * len(title)
    return f"{title}\n{bar}"


def main() -> None:
    parser = argparse.ArgumentParser(description="Print structured PM/DEV tasks")
    parser.add_argument("--db", help="Override TASK_REGISTRY_DB_PATH")
    parser.add_argument(
        "--state",
        action="append",
        help="Filter by state (can be provided multiple times)",
    )
    parser.add_argument("--assignee", help="Filter by assignee room")
    parser.add_argument(
        "--history",
        type=int,
        default=3,
        help="Number of updates per task to display (default: 3)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=25,
        help="Maximum tasks to show (default: 25)",
    )
    args = parser.parse_args()
    if args.db:
        configure_task_registry(args.db)
    registry = get_task_registry()
    records = registry.list_tasks(
        states=args.state,
        assignee_room=args.assignee,
        limit=args.limit,
        order_by="updated_ts DESC",
    )
    if not records:
        print("No tasks found.")
        return
    history_map = registry.list_updates_for_tasks(
        [r.task_id for r in records], per_task_limit=max(1, args.history)
    )
    for rec in records:
        print(fmt_heading(f"{rec.task_id} [{rec.state}]"))
        title = rec.title or rec.detail or "Untitled"
        print(title)
        if rec.assignee_room:
            label = rec.assignee_label or rec.assignee_room
            print(f"assignee: {label}")
        if rec.last_update_summary:
            print(f"summary: {rec.last_update_summary}")
        print(f"updated: {rec.updated_ts}")
        updates = history_map.get(rec.task_id) or []
        if updates:
            print("history:")
            for entry in updates:
                print(
                    f"  - #{entry.seq} {entry.status}: {entry.summary}"
                    f" ({entry.actor_room or entry.actor_kind})"
                )
                if entry.details:
                    print("    " + entry.details.replace("\n", "\n    "))
        print()


if __name__ == "__main__":
    main()
