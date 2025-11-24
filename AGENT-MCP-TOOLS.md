# Task Registry MCP Tools

Source: `server/mcp/task_registry.py` (protocol version `2025-11-21`).
All tools are exposed over MCP and forwarded to HTTP endpoints under
`TASK_REGISTRY_API_BASE` (default `http://localhost:8800`). Debug logging is
controlled by `TASK_REGISTRY_MCP_DEBUG`, `TASK_REGISTRY_MCP_RAW`, and the log
path `TASK_REGISTRY_MCP_LOG`.

**Server runtime (async)**
- The stdio server is now async and non-blocking: each `tools/call` runs in an
  asyncio task with a configurable semaphore. Use
  `TASK_REGISTRY_MCP_MAX_CONCURRENCY` (default `8`) to cap concurrent calls and
  `TASK_REGISTRY_MCP_CALL_TIMEOUT` (default `25` seconds, hard under rmcp’s 60s
  cap) to fail fast instead of head-of-line blocking.
- SSE is shared across waiters; if SSE connect exceeds the grace window
  (`TASK_REGISTRY_STREAM_GRACE`, default `2s`), calls immediately fall back to
  polling so other tools continue to run.
- Keep waits short and iterative (e.g., 20–30s loops) instead of one long call
  to avoid rmcp timeouts.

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
  - `source_path` (string) — path relative to DEV workspace. Prefixes like
    `repos/<repo>/…` are normalized away automatically.
  - `dest_path` (string) — destination under PM workspace.
- Optional fields:
  - `overwrite` (boolean) — whether to overwrite existing data (defaults to
    leave existing untouched).
- Behavior: Sends payload and reports copied count: `pm.copy_from_dev copied
  <copied> from <source_path> to <dest_path>`. HTTP errors now surface the
  server message (e.g., `404 source missing`) and set `is_error=True`.
- Debounce: task_get_state calls are locally debounced to ~5s; avoid sending
  faster polls from PM to reduce noise.

## task_wait_for_state
- Purpose: Short wait for a task to reach one of the requested states without
  holding the MCP RPC open for too long.
- Required fields:
  - `task_id` (string)
  - `states` (string or array) — e.g., `"ready_for_review"` or
    `["ready_for_review", "done"]`
- Optional fields:
  - `timeout_seconds` (number, default 45; hard-capped to 55 to stay under MCP RPC cap)
  - `interval_seconds` (number, default 2; minimum 2.0 to reduce 429s)
  - `history_limit` (integer) — include recent updates in the response
- Behavior: Listens to `/api/task_registry/stream` first (bounded by
  `TASK_REGISTRY_STREAM_GRACE`, default 2s), then falls back to polling with
  backoff. On timeout the response includes a retry hint with last state,
  last_seq/last_ts. Use short waits (30–45s) in a loop instead of a single
  long wait to avoid the 60s RPC cap.
- Env toggles: set `TASK_REGISTRY_STREAM_ENABLED=0` to disable SSE; adjust
  `TASK_REGISTRY_STREAM_GRACE` to shorten the SSE phase.

## task_heartbeat
- Purpose: Lightweight liveness/state ping for long-running work; intended to
  run frequently between short waits.
- HTTP target: `POST /api/task_registry/task.heartbeat`.
- Required fields:
  - `task_id` (string).
- Optional fields:
  - `history_limit` (integer, default 1) — include recent updates.
- Behavior: Returns `task` plus `resume` metadata (`last_seq`,
  `last_update_ts`, `state`, `server_time`) without blocking. Useful for
  heartbeat loops: heartbeat → short `task_wait_for_state` → heartbeat.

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
- Stop rules: If the HTTP response is 409/404 or the JSON body contains
  `"stop": true`, halt retries and request a new assignment instead of
  re-submitting updates.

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

Health preflight
- MCP handler caches `/api/task_registry/mcp.health` for 120s by default
  (`TASK_REGISTRY_HEALTH_INTERVAL`), so repeated calls avoid extra latency.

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

## Task ID rules (all tools)
- Use canonical IDs only: `task:<number>` or agreed slug; never prepend `task:`
  multiple times. The server rejects repeated `task:task` patterns.

## Patching from agents
- Preferred: built-in `apply_patch` helper.
- Shell fallback: pipe a unified diff into `tools/apply_patch.sh`, which wraps
  the system `patch`. Example:
  ```bash
  cat <<'PATCH' | tools/apply_patch.sh
  *** Update File: README.md
  @@
  -old
  +new
  PATCH
  ```
