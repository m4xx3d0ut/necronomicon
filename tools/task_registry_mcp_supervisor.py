#!/usr/bin/env python3
"""
Simple supervisor for the task registry MCP stdio server.

Keeps the server running with minimal restart/backoff so PM/DEV agents do not
hang on missing MCP tools when a terminal closes.
"""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path


def main() -> None:
    # Load env from repo root while keeping imports local to avoid lint E402.
    root_dir = Path(__file__).resolve().parent.parent
    if str(root_dir) not in sys.path:
        sys.path.insert(0, str(root_dir))

    from env_loader import load_dotenv

    load_dotenv()

    cmd = [sys.executable, "tools/task_registry_mcp_server.py"]
    log_path = Path(Path.cwd() / "var" / "logs" / "task_registry_mcp.log").expanduser()
    print(
        f"[mcp-supervisor] starting {cmd} (log: {log_path})",
        file=sys.stderr,
    )
    backoff = 1.0
    try:
        while True:
            start = time.time()
            proc = subprocess.Popen(cmd)
            ret = proc.wait()
            runtime = time.time() - start
            if ret == 0:
                # Normal stop; keep it down to avoid tight restarts
                print(
                    f"[mcp-supervisor] server exited cleanly after {runtime:.1f}s; "
                    "stopping",
                    file=sys.stderr,
                )
                break
            print(
                f"[mcp-supervisor] server exited (code {ret}) after "
                f"{runtime:.1f}s; restarting in {backoff:.1f}s",
                file=sys.stderr,
            )
            time.sleep(backoff)
            backoff = min(backoff * 2, 10.0)
    except KeyboardInterrupt:
        print("[mcp-supervisor] interrupted; exiting", file=sys.stderr)


if __name__ == "__main__":
    main()
