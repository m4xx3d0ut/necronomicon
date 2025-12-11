# DEV: Agent Fixture (repo=run-spec-agent-test)

## Create hello-world scaffold
- Initialize a minimal README that explains how to run the future agent repo.
- Add a `tasks/todo.md` file with a single unchecked item so we can confirm
  write access.
- Do not install dependencies; keep everything plain markdown/text.
- Status updates must use the MCP tool `dev_task_update` with the correct `task_id`.

---
# PM: INTEG TEST

## Smoke-verify agent fixture
- Goal: finish this baseline in at most two PM turns (copy + confirm). Keep it
  simple so PM/DEV agents can complete end-to-end without back-and-forth.
- Step 1 (Copy): use `pm_copy_from_dev` to pull `README.md` and `tasks/todo.md`
  from DEV into `review/task:3/`. No other files are required.
- Step 2 (Check & confirm):
  - Verify README contains the phrase `Run Spec agent fixture`.
  - Verify `tasks/todo.md` has exactly one unchecked `[ ]` item.
  - If both checks pass, call `pm_confirm_task` with `decision=accepted`.
  - If either check fails, call `pm_confirm_task` with `decision=changes_requested`
    and include the failing condition in `notes`.
- Optional: if pytest is available, you may run
  `python -m pytest tests/test_task_registry_mcp.py`, but skip this if the
  environment lacks pytest—do not block waiting for installs.
