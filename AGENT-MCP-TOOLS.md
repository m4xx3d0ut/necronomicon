# Task Registry MCP Tools

Source: `server/mcp/task_registry.py` (protocol version `2025-11-21`).
All tools are exposed over MCP and forwarded to HTTP endpoints under
`TASK_REGISTRY_API_BASE` (default `http://localhost:8800`). Debug logging is
controlled by `TASK_REGISTRY_MCP_DEBUG`, `TASK_REGISTRY_MCP_RAW`, and the log
path `TASK_REGISTRY_MCP_LOG`.

## pm_assign_task
- Purpose: PM room action to assign or reassign a task to a DEV agent.
- HTTP target: `POST /api/task_registry/pm.assign_task`.
- Required fields:
  - `task_id` (string) — stable ID such as `task:3`.
  - `dev_agent_id` (string) — DEV room name (`dev`, `dev1`, etc.).
  - `instructions` (string) — concrete instructions for the DEV agent.
- Optional fields:
  - `summary` (string) — one-line list summary.
  - `title`, `detail`, `spec_snippet`, `source_doc` (string).
  - `ordinal` (integer) — ordering hint.
  - `metadata` (object) — arbitrary metadata passthrough.
  - `pm_room` (string) — PM room identifier.
- Behavior: Builds payload with required and present optional keys, posts to the
  endpoint, and returns success text `pm_assign_task -> <task_id> [state] —
  Assigned to <dev_agent_id>`. Any HTTP or validation error is surfaced with
  `is_error=True`.

## pm_copy_from_dev
- Purpose: Copy files/dirs from a DEV workspace into PM workspace for
  integration or testing.
- HTTP target: `POST /api/task_registry/copy_from_dev`.
- Required fields:
  - `dev_room` (string) — source DEV room.
  - `source_path` (string) — path relative to DEV workspace.
  - `dest_path` (string) — destination under PM workspace.
- Optional fields:
  - `overwrite` (boolean) — whether to overwrite existing data (defaults to
    leave existing untouched).
- Behavior: Sends payload and reports copied count: `pm.copy_from_dev copied
  <copied> from <source_path> to <dest_path>`. Errors set `is_error=True`.

## dev_task_update
- Purpose: DEV heartbeat/status updates; also used for checkpoints and blockers.
- HTTP target: `POST /api/task_registry/dev.task_update`.
- Required fields:
  - `task_id` (string).
  - `status` (string) — expected values: `in_progress`, `blocked`,
    `ready_for_review`, `done`, `failed`.
  - `summary` (string) — one-line progress or blocker description.
- Optional fields:
  - `details` (string) — richer status text.
  - `actor_room` (string) — room sending the update.
  - `actor_kind` (string) — actor type.
  - `evidence` (array of objects) — each requires `type` and `content`
    strings.
- Behavior: Posts payload, emits success text `dev_task_update -> <task_id>
  [state] — <summary>`. HTTP/validation errors set `is_error=True`.

## pm_confirm_task
- Purpose: PM decision after reviewing DEV work; accepts or requests changes.
- HTTP target: `POST /api/task_registry/pm.confirm_task`.
- Required fields:
  - `task_id` (string).
  - `decision` (string) — `accepted` or `changes_requested`.
- Optional fields:
  - `notes` (string) — review notes.
  - `actor_room` (string) — PM room.
  - `actor_kind` (string) — actor type.
- Behavior: Posts decision, returns text `pm_confirm_task -> <task_id> [state]
  — <decision>`. Errors set `is_error=True`.

## task_registry_health
- Purpose: Lightweight MCP health probe for the task registry server.
- HTTP target: `POST /api/task_registry/mcp.health`.
- Input: No fields (empty object).
- Behavior: Returns text `task_registry_health -> <status>` where status is the
  backend response field `status`. Errors set `is_error=True`.

## task_get_state
- Purpose: Fetch a single task plus optional recent history.
- HTTP target: `POST /api/task_registry/task.get_state`.
- Required fields:
  - `task_id` (string).
- Optional:
  - `history_limit` (integer) — number of history entries (default 3).
- Behavior: Returns `task` payload with `history` when requested.

## pm_list_tasks_for_dev
- Purpose: List tasks assigned to a specific DEV room, with optional state filter.
- HTTP target: `POST /api/task_registry/pm.list_tasks_for_dev`.
- Required fields:
  - `dev_room` (string).
- Optional fields:
  - `states` (array or comma-separated string) — filter by state.
  - `limit` (integer) — cap number of tasks.
  - `history_limit` (integer) — history entries per task (default 3).
- Behavior: Returns `tasks` array; MCP text says how many tasks were returned.

## dev_publish_artifacts
- Purpose: DEV-side helper that copies one or more workspace paths into the PM
  workspace (wraps `pm_copy_from_dev` server-side).
- HTTP target: `POST /api/task_registry/dev.publish_artifacts`.
- Required fields:
  - `task_id` (string).
  - `paths` (array of strings) — paths relative to the DEV workspace.
- Optional fields:
  - `dev_room` (string) — defaults to `dev`.
  - `dest_prefix` (string) — destination prefix under PM workspace; defaults to
    `review/<task_id>/`.
  - `overwrite` (boolean).
- Behavior: Copies each path into `dest_prefix/<path>`, returning counts of
  `copied` and `failed` plus per-path results. Errors set `is_error=True`.
