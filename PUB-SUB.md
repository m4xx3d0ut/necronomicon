# PUB/SUB Coverage Plan

This repo still waits/polls the task registry for most coordination. To cut
rate-limit timeouts and shorten end-to-end runs, shift those waits to the
existing SSE streams.

## Current pain points (polling)
- `task_wait_for_state` / `task_get_state` in MCP (`server/mcp/task_registry.py`)
  hammer `/api/task_registry/task.get_state`, triggering 429s and stalls.
- PM integration tasks depend on those polls to detect `ready_for_review`.
- UI already uses `/events/{room}` SSE, but task registry waits are not
  hooked to any push channel.
- Long waits exceed the ~60s MCP RPC cap; single calls time out even when the
  backend is healthy, so we need short waits plus heartbeats.

## Existing publish side (we can subscribe to)
- `/api/task_registry/stream` (SSE) broadcasts task_registry events; a sample
  client lives in `tools/pm_task_stream_listener.py`.
- `/events/{room}` SSE already feeds chat/typing updates.

## Where to add push/subscribe
1) **MCP task_wait_for_state**
   - Add an SSE subscriber in the MCP handler that listens to
     `/api/task_registry/stream` and resolves waits when the target task_id hits
     a desired state.
   - Keep the current poll loop as a fallback only (network outage/stream drop).

2) **PM orchestrator**
   - When PM blocks on DEV readiness, prefer the SSE stream instead of calling
     `task_wait_for_state` directly; reuse the same subscriber shim as MCP.

3) **DEV/PM agents (optional)**
   - Surface stream events into the UI “typing” bubble for task state changes so
     humans see progress without extra polling.

## Minimal implementation sketch
- Shared client: small async SSE watcher (reuse `httpx.AsyncClient`) that:
  - subscribes to `/api/task_registry/stream`,
  - filters `task_id` and `state`,
  - resolves a Future/Queue for waiters,
  - reconnects with backoff on disconnect.
- MCP handler:
  - `task_wait_for_state` first awaits the SSE Future; if the stream is
    unavailable, fall back to current poll-with-backoff.
  - Keep waits short (30–45s) and pair them with `task_heartbeat` calls so the
    agent can run minute/hour-scale workflows without a single long RPC.
- PM orchestrator:
  - Optionally expose a helper `await_state(task_id, states)` that uses the same
    SSE watcher to drive auto-review and change-request flows.

## Tests to add
- Unit: fake SSE server emits state transitions; ensure `task_wait_for_state`
  returns without polling.
- Integration: run `pm_task_stream_listener.py` against dev server while a task
  moves `ready_for_review` → `done`; assert the listener sees events.
- Regression: stream dropout triggers reconnection, and wait still completes via
  fallback polling.

## Rollout notes
- Keep polling as fallback to avoid breaking headless environments.
- Add env toggle (e.g., `TASK_REGISTRY_STREAM_URL`) so CI can point at the SSE
  endpoint or disable it if needed.
