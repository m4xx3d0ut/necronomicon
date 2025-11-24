# PM Integration Retry Loop (PM_TEST_ITR_LIMIT)

This repository now supports an automatic PM→DEV retry loop for integration
tasks that fail PM checks.

## Behavior
- When PM confirms an integration task with `changes_requested`, the system
  auto-creates a follow-up DEV task (next `task:N`) carrying the PM findings.
- The loop repeats until `PM_TEST_ITR_LIMIT` (default: 3) is reached.
- Each follow-up is assigned immediately via the task registry and nudges DEV
  with structured status reminders.
- If the iteration cap is hit, the parent integration task is set to
  `BLOCKED`, no further auto follow-ups are created, PM/DEV generation is
  halted, and a clear notice is sent. PM must reopen (or create a new task) to
  continue.
- Task:1 (original DEV work) remains done; integration tasks stay PM-owned;
  follow-ups are new DEV tasks.

## Configuration
- `PM_TEST_ITR_LIMIT` (env, default `3`) — maximum DEV follow-up cycles that
  PM auto-spawns after a failed integration check.

## Files changed
- `server/app.py` — follow-up loop, cap handling, BLOCKED on limit reached.
- `server/db.py` — `add_single_task_with_meta` helper for follow-up tasks.

## Runbook: backup/restore and re-kick
1) **Snapshot current state**
   ```bash
   cp -a var var.bak-$(date +%Y%m%d%H%M%S)
   ```
2) **Restore snapshot**
   ```bash
   # stop backend/adapter/MCP first
   rm -rf var
   cp -a var.bak-<timestamp> var
   ```
3) **Re-kick from that state**
   - Start backend: `make dev-backend`
   - Start adapter: `python tools/codex_local_adapter.py`
   - Start MCP (supervised): `make mcp-task-registry-supervise`
   - In PM, send a `pm_confirm_task` with `decision=changes_requested` on the
     integration task to trigger iteration 1 of the loop.

## Observability
- Logs: `var/logs/task_registry_mcp.log`, `var/logs/pm.jsonl`, `var/logs/dev.jsonl`.
- Registry DB: `var/task_registry.db` (task states/updates).

## Possible future hardening
- Show remaining iteration budget in the Tasks panel.
- Auto-attach PM failure artifacts (logs/test output) to follow-up tasks.
- Reject `accepted` if required fixtures/phrases are still missing.
- Admin override to reset iteration counter for intentional extra cycles.
