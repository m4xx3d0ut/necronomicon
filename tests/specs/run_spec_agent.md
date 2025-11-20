# DEV: Agent Fixture (repo=run-spec-agent-test)

## Create hello-world scaffold
- Initialize a minimal README that explains how to run the future agent repo.
- Add a `tasks/todo.md` file with a single unchecked item so we can confirm write access.
- Do not install dependencies; keep everything plain markdown/text.
- Status updates must use the MCP tool `dev.task_update` with the correct `task_id`.

---
# PM: INTEG TEST

## Smoke-verify agent fixture
- Ensure `README.md` exists and references "Run Spec agent fixture".
- Confirm `tasks/todo.md` still contains the unchecked item.
- Call pm.confirm_task with task_id='task:pm' and decision='accepted' once both files exist.
