# Codex Approvals: Design for Frontend Prompts

This document outlines how to implement interactive approval prompts in the HTMX UI so that Codex actions which require user consent can be approved or denied without changing `.env` to `CODEX_APPROVAL_POLICY=never`.

## Objectives

- Support all approval modes: `untrusted`, `on-request` (default), `on-failure`, `never`.
- Show clear, non-blocking prompts in the PM/DEV panes when approvals are needed.
- Provide Approve/Deny actions, record audit logs, and unblock the Codex turn immediately after a decision.
- Work for both execution paths:
  - Legacy adapter path (Node `codex-adapter` using the TypeScript SDK).
  - MCP SDK path (Python `server/codex_sdk.py`) when `FEATURE_CODEX_MCP=1`.

## Event Contract

We standardize on a single UI-facing event shape, regardless of backend path. When approval is required, the backend emits an SSE event:

- type: `approval_request`
- id: unique string (thread/turn scoped)
- room: `pm` or `dev` (originating room)
- scope: hint (e.g. `tool_call`, `command_execution`, `file_change`)
- name: human label (e.g. tool name, command)
- detail: short description text
- arguments: object or redacted string for display

On decision, the backend emits:

- type: `approval_resolved`
- id: the request id
- decision: `approved` | `denied`
- by: user identifier (if available)
- reason: optional text

These events appear in the same SSE stream the UI already consumes (`/events/{room}`).

## Backend Integration

### A. MCP SDK Path (FEATURE_CODEX_MCP=1)

- Source events: `server/codex_sdk.py` already sees SDK events such as `mcp_approval_requested` and `mcp_approval_response`.
- Change: translate those into the standardized UI events above instead of plain logs.
- State: keep a pending-approvals registry keyed by `(room, request_id)` with payload data and an asyncio `Future` the turn awaits.
- New endpoint: `POST /ui/codex/approval/{room}`
  - form/json: `{ id: string, decision: "approve" | "deny", reason?: string }`
  - effect: resolve the pending Future; forward decision to the SDK if an explicit API exists; otherwise, set an internal flag that unblocks the turn with the chosen decision.
- Audit: append a timeline event `evt` with text `approval <approved|denied>: <name>` and persist the request/decision in a new table `approvals` (optional for first pass).

Pseudo-steps in `server/codex_sdk.py` stream loop:

- On `mcp_approval_requested(data)`: allocate `req_id`, store payload, `await` a Future; emit `approval_request` SSE.
- On HTTP POST decision: set Future result (`approved`/`denied`), emit `approval_resolved` SSE; continue/abort execution accordingly.

Notes:
- If the SDK exposes a response API (e.g., `client.respondApproval(req_id, decision)`), call it; otherwise, guard execution locally based on decision.

### B. Legacy Adapter Path (Node `codex-adapter`)

- Current SDK (TS) does not emit explicit approval request events in the message stream. If/when the SDK adds such events, the adapter should:
  - Detect `approval_requested` (or equivalent) and immediately `res.write` an SSE `approval_request` with the standardized payload.
  - Hold the turn (or rely on the CLI’s built-in wait) until a decision arrives.
  - Add an endpoint `/codex/approval` (adapter) that accepts `{ threadId, requestId, decision }` and forwards to the CLI/SDK if supported.
- Until then, approvals in legacy mode will be best-effort (UI can’t resolve them); default to `on-request` for normal flows and use `never` during CI.

## Server Endpoints (App)

- `POST /ui/codex/approval/{room}`
  - AuthZ: require logged-in session or BASIC auth if configured.
  - Body: `id`, `decision` (`approve`|`deny`), optional `reason`.
  - Behavior: resolve the pending approval for that room; emit `approval_resolved` to SSE; write audit entry.

- Optional: `GET /ui/codex/approvals/{room}`
  - Returns JSON of current pending approvals for polling-based UI, though SSE is primary.

## UI/HTMX

- New partial: `web/templates/partials/_approvals.html`
  - Renders a stack of pending approvals for the active room.
  - Each card displays `scope`, `name`, redacted `arguments`, and Approve/Deny buttons.
  - Buttons `hx-post` to `/ui/codex/approval/{room}` with `id` and decision.

- SSE handling (web/static/app.js):
  - On `approval_request`: render/insert the card into the approvals area.
  - On `approval_resolved`: mark the card resolved (fade out) and append a small audit line into the timeline.

- Accessibility: focus the first pending approval, keyboard shortcuts `a`/`d` with confirmation.

## Data Model (Optional, Phase 2)

Create `approvals` table for audit trail:

- `id` TEXT PRIMARY KEY
- `room` TEXT
- `scope` TEXT
- `name` TEXT
- `requested_at` DATETIME
- `arguments` TEXT (redacted JSON)
- `decision` TEXT NULL (`approved`/`denied`)
- `decided_at` DATETIME NULL
- `decided_by` TEXT NULL
- `reason` TEXT NULL

First pass can be in-memory only; persist later for compliance.

## Security & Privacy

- Redact credentials and large payloads before emitting to UI.
- Restrict approval endpoints to trusted users; integrate with existing BASIC auth or future session auth.
- Rate‑limit the endpoint and log all decisions.
- Enforce origin checks for SSE and HTMX posts via `CORS_ALLOW_ORIGINS` and CSRF if sessions are added.

## Configuration

- `CODEX_APPROVAL_POLICY`: one of `untrusted`, `on-request`, `on-failure`, `never` (per-room override via `/approvals`).
- `FEATURE_CODEX_MCP`: when `1`, use MCP SDK path which already surfaces approval hooks we can translate.
- Optional: `CODEX_APPROVALS_REQUIRE_LOGIN=1` to restrict UI actions.

## Testing Plan

- Unit tests (server):
  - Simulate `approval_request` injection → assert SSE emission and registry state.
  - POST approve/deny → assert SSE `approval_resolved` and unblocked coroutine.

- Integration tests (MCP path):
  - Mock Codex SDK events to emit `mcp_approval_requested` → drive UI POST → verify continuation.

- E2E (future, adapter path):
  - When SDK exposes approvals, add a fixture in `codex-adapter` that triggers an approval and assert the full flow.

## Rollout Plan

1) MCP path first (FEATURE_CODEX_MCP=1): add event translation + app endpoint + UI partial.
2) Add DB audit (optional).
3) Adapter path later when the TypeScript SDK exposes approval APIs/events.

## Open Questions

- Final SDK event names and response APIs for approvals (TS + Rust).
- Whether to block turns at the adapter layer vs. letting CLI block and keep the SSE stream alive.
- Multi-tenant support for approvals (per-room vs. global queue).

## Summary

- We’ll standardize approval events and add a minimal UI to approve/deny.
- Implement first on the MCP path where we already observe approval-related events.
- Once the TS SDK exposes approval hooks, mirror the same event/endpoint contract in the Node adapter.
