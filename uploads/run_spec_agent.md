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
- Ensure the task-registry MCP server is running (e.g., `make
  mcp-task-registry-supervise`) before starting these checks.
- In sandbox, avoid live SSE/network checks; run unit tests instead:
  `pytest tests/test_task_registry_mcp.py`.
- Before running pytest, copy `tests/test_task_registry_mcp.py` from DEV into
  `review/task:2/tests/` (skip if it is absent in DEV and ask DEV to add/restore
  it first). If the file is missing, do not run pytest—request the DEV to add it.
- Use `task_wait_for_state` on task:1 for `ready_for_review` (timeout 90s,
  interval 5s); fall back to `task_get_state` if the wait tool is unavailable.
- Copy `README.md` and `tasks/todo.md` from DEV via `pm_copy_from_dev` into
  `review/task:2/`.
- Verify README mentions "Run Spec agent fixture" and the TODO file still has a
  single unchecked item.
- Call `pm_confirm_task` on task:2 with decision `accepted` if checks pass,
  otherwise `changes_requested`.
- After PM is DONE, advise the USER to run live network checks (start backend
  and `python tools/pm_task_stream_listener.py --url http://localhost:8800/api/task_registry/stream`).
