# Run Spec CLI Test Guide

Use this to exercise the Run Spec flow end-to-end without shims, using the real
Codex CLI and the golden MCP wiring.

## 1) Prepare a scratch environment
- Pick an isolated temp root (example uses `/tmp/runspec-real`):
```bash
export DB_PATH=/tmp/runspec-real/data.db
export CODEX_HOME=/tmp/runspec-real/codex
export PM_WORKDIRS=/tmp/runspec-real/pm
export TASK_REGISTRY_MCP_LOG=/tmp/runspec-real/task_registry_mcp.log
export TASK_REGISTRY_MCP_DEBUG=1
export TASK_REGISTRY_MCP_RAW=0
```
- Ensure the real Codex CLI is reachable:
  ```bash
  export CODEX_BIN=codex   # or absolute path to your installed codex binary
  ```

## 2) (Optional) Quick MCP health probe
- Confirm the task registry MCP server script can start:
```bash
python tools/task_registry_mcp_server.py --health
```
  Success prints `task_registry_health -> ok`. If it fails, fix environment
  before proceeding.
- The MCP server is async/non-blocking. Tune if needed:
  - `TASK_REGISTRY_MCP_MAX_CONCURRENCY` (default 8) caps concurrent tool calls.
  - `TASK_REGISTRY_MCP_CALL_TIMEOUT` (default 25s; stays under the rmcp 60s cap).
  Prefer short wait loops (e.g., 20–30s) rather than a single long wait to avoid
  timeouts.
- If the PM workspace is read-only, the SQLite registry will fall back to a
  writable temp path (`/tmp/core-dev-pm-chat-htmx/data.db`). Set `DB_PATH` if
  you need a specific location.

## 3) Run the Run Spec CLI with dispatch
- Execute against the single-agent spec and auto-dispatch tasks:
```bash
python tools/run_spec_cli.py tests/specs/run_spec_agent.md --dispatch --clear
```
- Expected stdout highlights:
  - `Created dev agents: dev`
  - `Dispatched 1 task(s)`
  - Task list shows task 1 `in_progress` (DEV scaffold) and task 2 `todo`
    (PM smoke verify).
- If you see `codex binary not found` or `task_registry MCP server not
  advertised yet`, re-check `CODEX_BIN`, PATH, and step 2.

## 4) Observe logs
- Main run output (if you redirected): e.g., `/tmp/runspec-real/run.log`.
- MCP debug log: `/tmp/runspec-real/task_registry_mcp.log`.
  Consult this if dispatch hesitates on MCP readiness.

## 5) Drive the PM/DEV loop (manual)
- Start Codex (or codex-local adapter) as you normally do so the DEV agent can
  execute the assigned work and issue `dev_task_update` calls.
- Wait for DEV to mark `ready_for_review` and for PM to `pm_confirm_task`. The
  run spec completes when task 2 (PM smoke verify) is accepted.

## 6) Cleanup
- Remove the scratch directory when done:
```bash
rm -rf /tmp/runspec-real
```

Notes:
- GOLDEN-EXEC.md documents the inline MCP config flags; the CLI paths here
  already apply that wiring when calling `codex mcp list` and during dispatch.
