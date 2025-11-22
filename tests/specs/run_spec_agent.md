# DEV: Agent Fixture (repo=run-spec-agent-test)

## Create hello-world scaffold
- Initialize a minimal README that explains how to run the future agent repo.
- Add a `tasks/todo.md` file with a single unchecked item so we can confirm write access.
- Do not install dependencies; keep everything plain markdown/text.
- Status updates must use the MCP tool `dev_task_update` with the correct `task_id`.

---
# PM: INTEG TEST

## Smoke-verify agent fixture
- Ensure `README.md` exists and references "Run Spec agent fixture".
- Confirm `tasks/todo.md` still contains the unchecked item.
- Copy evidence from DEV using `pm_copy_from_dev` with paths relative to the DEV
  workspace (e.g., `README.md`, not `repos/<repo>/README.md`).
- Poll task state no more than once every 5 seconds; wait for DEV
  `ready_for_review` before re-checking.
- Call pm_confirm_task with task_id='task:2' and decision='accepted' once both
  files exist.
