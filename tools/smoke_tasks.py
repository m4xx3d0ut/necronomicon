#!/usr/bin/env python3
"""End-to-end smoke flow for the structured task registry."""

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


def main() -> None:
    parser = argparse.ArgumentParser(description="Structured task registry smoke test")
    parser.add_argument("--db", help="Override TASK_REGISTRY_DB_PATH")
    parser.add_argument("--task-id", default="task:smoke", help="Task id to reuse")
    parser.add_argument("--dev", default="dev0", help="Assignee room (default: dev0)")
    args = parser.parse_args()
    if args.db:
        configure_task_registry(args.db)
    registry = get_task_registry()
    print(f"[setup] using task id {args.task_id}")
    registry.create_or_update_task(
        args.task_id,
        title="Smoke test task",
        detail="Seeded by tools/smoke_tasks.py",
        source_doc="smoke",
    )
    record = registry.assign_task(
        task_id=args.task_id,
        dev_room=args.dev,
        summary="Implement demo feature",
        instructions="touch demo.txt",
        assignee_label=args.dev,
    )
    print(f"[assign] state={record.state}")
    record = registry.record_update(
        task_id=args.task_id,
        status="blocked",
        summary="Need env vars",
        details="SECRET_KEY missing",
        actor_room=args.dev,
        actor_kind="dev",
    )
    print(f"[blocked] state={record.state}")
    record = registry.record_update(
        task_id=args.task_id,
        status="in_progress",
        summary="Unblocked after PM response",
        details="continuing",
        actor_room=args.dev,
        actor_kind="dev",
    )
    record = registry.record_update(
        task_id=args.task_id,
        status="ready_for_review",
        summary="Patch ready",
        details="tests pass",
        actor_room=args.dev,
        actor_kind="dev",
    )
    print(f"[rfr] state={record.state}")
    record = registry.confirm_task(
        task_id=args.task_id,
        decision="accepted",
        notes="Looks good",
    )
    print(f"[done] state={record.state}")
    history = registry.list_updates(args.task_id)
    print(f"history entries: {len(history)}")


if __name__ == "__main__":
    main()
