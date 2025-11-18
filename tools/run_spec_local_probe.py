from __future__ import annotations

import argparse
import asyncio
import os
from pathlib import Path


async def _run(md: str) -> tuple[list[dict], str]:
    # Force PM to use codex-local for extraction
    os.environ.setdefault("FEATURE_CODEX_PM", "1")
    os.environ.setdefault("PROVIDER", "codex-local")

    from server.pm_orchestrator import extract_tasks_from_markdown

    return await extract_tasks_from_markdown(md, room="pm")


def main() -> None:
    p = argparse.ArgumentParser(description="Probe Run Spec extraction via codex-local")
    p.add_argument(
        "--spec",
        help="Path to a markdown spec file (defaults to a tiny sample)",
    )
    args = p.parse_args()

    if args.spec:
        md = Path(args.spec).read_text(encoding="utf-8")
    else:
        md = (
            "# Sample Feature Spec\n\n"
            "## Implement Run Spec\n"
            "- Parse markdown into actionable tasks.\n"
            "- Return JSON with tasks: title + detail.\n"
        )
    tasks, schema = asyncio.run(_run(md))
    # Pretty-print minimal result for humans and CI
    print(f"schema: {schema}")
    print("tasks:")
    for t in tasks:
        print(f"- {t.get('title')}: {t.get('detail')}")


if __name__ == "__main__":
    main()
