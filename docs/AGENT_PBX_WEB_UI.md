# Agent PBX Web UI Operator Guide

This guide covers the current Necronomicon runtime: a PBX-first,
host-served Starlette/HTMX web UI for Agent PBX operators.

## Current Runtime

Active entrypoint:

- `server/app.py` exports `app` and `create_app` from `server.pbx_app`.
- `server/pbx_app.py` owns routes, HTMX fragments, BasicAuth, CORS, rate limits,
  and browser-safe rendering.
- `server/pbx_client.py` is the server-side Agent PBX HTTP client.
- `server/pbx_delivery.py` resolves direct tmux versus queue delivery.
- `server/pbx_tmux.py` owns local same-host tmux discovery, capture, scoring,
  direct paste, and safe key helpers.
- `web/templates/pbx/` and `web/static/pbx.js` provide the active browser UI.

Source-of-truth boundaries:

- Agent PBX is authoritative for agents, threads, commands, campaigns, forks,
  Joplin status, and PR/issue context.
- Necronomicon does not use its old local chat/task database as PBX authority.
- The browser does not call Agent PBX directly.
- `AGENT_PBX_TOKEN` is read only by the server process. Browser responses show
  whether a token is configured but never reveal the token value.

Legacy quarantine:

- The former PM/DEV/Codex adapter/task-registry monolith is preserved in
  `server/legacy_app.py`.
- Legacy routes and local orchestration are not mounted by the active app.
- Historical documentation remains in the repo, but current usage should start
  from this PBX guide and `README.md`.

## Setup And Run

Install dependencies:

```bash
python3 -m venv .venv
.venv/bin/pip install -U pip
.venv/bin/pip install -e '.[dev]'
```

Required Agent PBX environment:

| Variable | Purpose |
| --- | --- |
| `AGENT_PBX_URL` | Agent PBX daemon URL. Defaults to `http://127.0.0.1:8767`. |
| `AGENT_PBX_TOKEN` | Server-side bearer token for Agent PBX HTTP requests. |
| `AGENT_PBX_OPERATOR_ID` | Operator identity used for campaign/Joplin actions. |

Accepted URL/operator fallbacks:

- URL: `AGENT_PBX_URL`, then `AGENT_PBX_SERVER_URL`, then `PBX_SERVER_URL`.
- Operator: `AGENT_PBX_OPERATOR_ID`, then `AGENT_PBX_AGENT_ID`, then
  `web-operator`.

Recommended same-host delivery environment:

| Variable | Purpose |
| --- | --- |
| `PBX_HOST_ID` or `AGENT_PBX_HOST_ID` | Local host id matched against fork metadata. |
| `HOSTNAME` | Included as a fallback local host id. |

Web server and browser-safety environment:

| Variable | Purpose |
| --- | --- |
| `BACKEND_HOST` | Bind host used by `make dev-backend`; default `0.0.0.0`. |
| `BACKEND_PORT` | Bind port used by `make dev-backend`; default `8800`. |
| `BASIC_AUTH_USER` / `BASIC_AUTH_PASS` | Optional login form and session cookie. |
| `CORS_ALLOW_ORIGINS` | Comma-separated CORS allow-list; default `*`. |
| `RATE_LIMIT_PER_MIN` | Request rate limit used by shared security middleware. |
| `PBX_UI_REFRESH_SECONDS` | Browser snapshot refresh interval; minimum 5 seconds. |
| `PBX_TMUX_REFRESH_SECONDS` | Live pane refresh interval; default 4 seconds. |
| `PBX_TMUX_CAPTURE_LINES` | Lines captured from the selected tmux pane; default 200. |
| `PBX_TMUX_IDLE_SECONDS` | Age before unchanged capture is shown as idle; default 60. |
| `PBX_TMUX_STALE_SECONDS` | Age before unchanged capture is shown as stale; default 300. |
| `PBX_WEB_TMUX_BRACKETED_PASTE` | Set `0` to disable bracketed paste. |
| `PBX_WEB_TMUX_SUBMIT_DELAY_SECONDS` | Delay before separate Enter submit; default `0.08`. |
| `DEBUG` | Set `1` for Starlette debug mode. |

Run the active PBX web UI:

```bash
set -a
source .env 2>/dev/null || true
set +a
.venv/bin/uvicorn server.app:app --reload --host "${BACKEND_HOST:-0.0.0.0}" --port "${BACKEND_PORT:-8800}"
```

Equivalent make target:

```bash
make dev-backend
```

Use `make dev-backend-noreload` for a steadier process during manual smoke
tests. The old `make dev` still starts the historical Codex adapter sidecar and
is not needed for the PBX web UI.

Same-host assumptions for direct tmux:

- The web UI process runs on the same host as the target report-mode fork.
- The fork or agent metadata includes a valid `tmux_pane_id`.
- The fork or agent metadata includes a host id matching `PBX_HOST_ID`,
  `AGENT_PBX_HOST_ID`, or `HOSTNAME`, or marks `same_host` as true.
- The host has `tmux` available and the web UI process can paste into the pane.
- Manual pane selection and per-agent direct toggles are stored in the running
  web process. They are not persisted to PBX until PBX exposes a web-safe
  settings API.

## UI Panels

### Agent Roster

The left roster is loaded from `GET /v1/agents`. It displays agent name or id,
project, effective status, action-required state, queue count, and starred state
when those fields are returned by PBX.

Selecting an agent loads the Latest/Thread panel for that agent.

### Latest / Thread

The thread panel calls:

```text
GET /v1/agents/{agent_id}/thread?limit=N
```

Agent PBX may return a plain list. The PBX client normalizes list responses into
`{agent_id, events}` so templates can render a stable shape. If no thread events
are returned, the panel still shows latest report fields from the roster
snapshot.

When the selected agent reports `latest_report_action_required`, the panel shows
Plan Options / Operator Input controls. If PBX returns structured
`plan_options` on thread/report items, the web UI renders each option as a
selectable action with `auto`, `tmux`, or `queue` delivery. The manual input
remains available for `/plan:N` or free-form option text and sends a message
like:

```text
Selected plan option: <option>
Operator notes: <notes>
```

Delivery for plan selections uses the same resolver as normal follow-up
delivery.

### Direct tmux / Live Pane

The selected-agent view includes a Direct tmux / Live Pane panel. It uses local
host tmux commands only; it does not call PBX as a caller and does not drain
queues.

The panel provides:

- pane discovery using TUI-style `tmux list-panes` fields,
- cwd/project/agent scoring,
- metadata pane preference,
- exact unavailable reasons for no pane, ambiguous match, disabled direct mode,
  invalid metadata, or tmux failure,
- auto-match, manual select, detach, and per-agent direct enable/disable
  controls,
- `capture-pane` output with active/idle/stale/unavailable liveness,
- safe direct key helpers for Escape and Ctrl-C.

Manual pane selection and direct toggles affect the delivery resolver for the
running web process. `Detach` clears the selected pane and disables direct tmux
for that agent so subsequent `auto` delivery queues until direct mode is
re-enabled.

### Delivery Composer

Each selected agent has a composer with three modes:

- `auto`: direct tmux for same-host report-mode forks when available, otherwise
  queue.
- `tmux`: request direct tmux and fall back to queue if tmux is unavailable.
- `queue`: always post to the PBX command queue.

Queued delivery posts to `/v1/commands` with command type `send_input`.

The composer preserves multiline input and slash commands exactly. Direct tmux
delivery uses TUI-compatible buffer paste, bracketed paste by default, and a
separate Enter submit.

### Campaigns / Assignments

Campaigns are loaded from:

```text
GET /v1/operator/campaigns
```

The panel renders campaign objective, criteria, assignments, and assignment
state. Operators can:

- Send campaign follow-up to an assignment target.
- Report an assignment as `needs_followup`, `complete`, or `blocked`.
- Finish a campaign as `complete`, `blocked`, or `canceled`.

The server-side PBX client posts those actions to the `/v1/operator/campaigns`
routes documented below.

### Forks / DAG

Fork records are loaded from:

```text
GET /v1/operator/forks
```

The panel shows fork id, source caller id, status, campaign id, tmux pane,
host id, and returned DAG edges. These fields also feed delivery resolution when
an agent and fork can be matched by `source_caller_agent_id` or `fork_agent_id`.

### Queue / Nohup

The queue panel is derived from agent snapshot fields such as
`queued_command_count`, `oldest_queued_command_age_seconds`, and
`metadata.pbx_mode`.

This panel is visibility only. It does not poll as caller agents in report mode.
Caller command pickup remains explicit nohup behavior owned by Agent PBX caller
sessions.

### Joplin

The Joplin panel reads:

```text
GET /v1/joplin/status
```

When available, operators can create a Markdown note through:

```text
POST /v1/joplin/documents
```

The web form sends project, title, and body. The PBX client adds the configured
operator id as `agent_id`.

### PR / Issue Context

The PR/issue panel is read-only. It fetches context through:

```text
GET /v1/agents/{agent_id}/pull-requests/{number}
GET /v1/agents/{agent_id}/issues/{number}
```

Merge, comment, close, and issue-clear actions are intentionally deferred until
PBX exposes stable web-safe mutation APIs.

The web UI can send safe review/mitigation prompt helpers for fetched context.
Those prompts use the same `auto`/`tmux`/`queue` delivery resolver as the main
composer.

### Delivery Audit

The Delivery Audit panel is a local web ledger for operator-visible delivery
results. It shows queued, tmux-sent, queued-after-fallback, and failed actions
with target agent, requested mode, selected channel, pane, fallback reason, and
timestamp.

PBX remains authoritative for queue and campaign history. Web-originated direct
tmux sends are best-effort recorded to PBX as operator reports through:

```text
POST /v1/agents/{operator_agent_id}/reports
```

This is the closest public PBX-supported audit equivalent when Necronomicon, not
the PBX operator service, owns the local tmux paste. If that report call fails,
the direct send result remains visible in the local Delivery Audit panel and the
action result shows the audit failure.

### PBX Health / Admin

The health panel is derived from snapshot status and `browser_safe_config()`.
It shows:

- sanitized Agent PBX daemon URL,
- configured operator id,
- token configured/missing state,
- snapshot fetch errors by subsystem,
- known deferred parity gaps.

`GET /health` returns the same browser-safe health information as JSON.

## Delivery Resolution

Delivery target metadata is merged from the selected agent and matching fork.
The resolver uses:

- `metadata.tmux_pane_id` or `fork.tmux_pane_id`,
- `metadata.pbx_mode`,
- `metadata.pbx_nohup_explicit`,
- web-local `metadata.tmux_direct_enabled`,
- `metadata.same_host`,
- host metadata keys `local_codex_host_id`, `codex_host_id`, and `host_id`.

`auto` selects direct tmux only when all of these are true:

- the target has a valid tmux pane id,
- the target is not nohup,
- direct tmux is not disabled for the selected agent,
- `pbx_mode` is `report`,
- the target is same-host.

Otherwise, `auto` queues through Agent PBX.

Explicit `queue` always queues. Explicit `tmux` uses tmux only when the same
eligibility checks pass; otherwise it queues with a fallback reason.

If a tmux paste fails after being selected, `DeliveryService` queues the same
message through Agent PBX with:

```json
{
  "agent_id": "<agent-id>",
  "type": "send_input",
  "payload": {
    "message": "<message>",
    "fallback_from": "tmux",
    "fallback_reason": "<tmux error>",
    "requested_delivery": "auto",
    "tmux_pane_id": "%12"
  }
}
```

The UI renders the fallback summary, pane, reason, and timestamp in the action
result and Delivery Audit panel.

Structured delivery logs are emitted server-side with fields for agent id,
requested mode, selected channel, decision reason, tmux pane, success state, and
fallback reason.

## Agent PBX HTTP Routes

The PBX client uses the daemon's real `/v1` routes first. Older unversioned or
`/api` candidates remain as compatibility fallbacks, but operators should expect
the `/v1` shapes below.

### Snapshot Reads

```text
GET /v1/agents
GET /v1/operator/campaigns
GET /v1/operator/forks
GET /v1/joplin/status
```

`snapshot()` loads these concurrently and returns:

```json
{
  "agents": [],
  "campaigns": [],
  "forks": [],
  "joplin": {},
  "health": {
    "base_url": "http://127.0.0.1:8767",
    "token_configured": true,
    "operator_agent_id": "web-operator",
    "status": "ok",
    "errors": {}
  }
}
```

### Thread Read

```text
GET /v1/agents/{agent_id}/thread?limit=100
```

Plain-list responses are normalized to:

```json
{
  "agent_id": "<agent-id>",
  "events": []
}
```

### Queue Command

```text
POST /v1/commands
```

Payload:

```json
{
  "agent_id": "<agent-id>",
  "type": "send_input",
  "payload": {
    "message": "<message>"
  }
}
```

The versioned endpoint uses the field `type`. The legacy field
`command_type` is not sent to `/v1/commands`.

### Direct tmux Audit

When a direct tmux paste succeeds from the web host, Necronomicon makes a
best-effort audit report as the configured operator:

```text
POST /v1/agents/{operator_agent_id}/reports
```

The report metadata includes `source: necronomicon_web_ui`,
`target_agent_id`, a short `message_preview`, and the delivery decision. This
does not replace PBX command/campaign history; it fills the gap where the web
host, rather than the PBX operator service, performed the local tmux paste.

### Campaign Actions

Follow-up:

```text
POST /v1/operator/campaigns/{campaign_id}/followups
```

```json
{
  "operator_agent_id": "<operator-id>",
  "campaign_id": "<campaign-id>",
  "target_agent_id": "<target-agent-id>",
  "assignment_id": "<assignment-id-or-null>",
  "message": "<message>",
  "delivery": "auto"
}
```

Assignment report:

```text
POST /v1/operator/campaigns/{campaign_id}/assignments/{assignment_id}/report
```

```json
{
  "operator_agent_id": "<operator-id>",
  "campaign_id": "<campaign-id>",
  "assignment_id": "<assignment-id>",
  "state": "complete",
  "summary": "<summary>",
  "detail": "<detail>"
}
```

Campaign finish:

```text
POST /v1/operator/campaigns/{campaign_id}/finish
```

```json
{
  "operator_agent_id": "<operator-id>",
  "campaign_id": "<campaign-id>",
  "status": "complete",
  "summary": "<summary>",
  "detail": "<detail>"
}
```

### Joplin

```text
GET /v1/joplin/status
POST /v1/joplin/documents
```

Document payload:

```json
{
  "agent_id": "<operator-id>",
  "project": "<project>",
  "title": "<title>",
  "body": "<markdown>"
}
```

### PR And Issue Context

```text
GET /v1/agents/{agent_id}/pull-requests/{number}
GET /v1/agents/{agent_id}/issues/{number}
```

These are read-only in the web UI. Merge, close, comment, and issue-clear
mutations are deferred.

### Browser Event Stream

The current browser route is:

```text
GET /events/pbx
```

It performs derived snapshot polling and emits small browser refresh events.
It does not proxy `/v1/events/stream` yet, and it does not poll as caller agents.
A future pass should subscribe to or proxy `/v1/events/stream` only after the
daemon exposes a browser-safe event contract.

## Validation

Docs and PBX-focused validation:

```bash
rg -n "Agent PBX|/v1/commands|PBX_TMUX_REFRESH_SECONDS" README.md docs/AGENT_PBX_WEB_UI.md config/.env.example
python -m py_compile server/app.py server/pbx_app.py server/pbx_client.py server/pbx_delivery.py server/pbx_tmux.py
PYTHONPATH="$PWD/.venv/lib/python3.10/site-packages" python -m pytest -q tests/test_pbx_client.py tests/test_pbx_delivery.py tests/test_pbx_tmux.py tests/test_pbx_app.py
git diff --check
```

If ambient `python` does not have Jinja2 but `.venv` does, keep using the
`PYTHONPATH` form above so app rendering tests are not skipped. In the current
operator environment, ambient `python` resolves to the Agent PBX venv while the
Necronomicon rendering dependencies are in this repo's `.venv`.

App rendering tests alone:

```bash
PYTHONPATH="$PWD/.venv/lib/python3.10/site-packages" python -m pytest -q tests/test_pbx_app.py -rs
```

Those tests require `jinja2`, `python-multipart`, `httpx`, and the Starlette
test dependencies declared in `pyproject.toml`.

Manual browser smoke prerequisites:

- Agent PBX daemon reachable at `AGENT_PBX_URL`.
- `AGENT_PBX_TOKEN` configured in the server environment.
- `BASIC_AUTH_USER` and `BASIC_AUTH_PASS` known if BasicAuth is enabled.
- For direct tmux smoke: same-host fork metadata and accessible tmux pane.

Smoke sequence:

```bash
make dev-backend-noreload
curl -sf http://localhost:${BACKEND_PORT:-8800}/health
```

Then open `http://localhost:${BACKEND_PORT:-8800}` and verify the roster,
thread, health, delivery result, campaign fragments, Joplin panel, and
PR/issue lookup render without exposing the PBX token.

## Deferred Parity Gaps

The active code exposes these markers through `DEFERRED_PBX_PANELS` and the
health panel:

- `star_dismiss_mutation`: the roster displays starred/dismissed data when PBX
  returns it, but the web UI does not mutate those fields until PBX exposes a
  stable API.
- `merge_issue_close`: PR and issue panels fetch read-only context; merge,
  comment, close, and issue-clear remain TUI or future PBX API actions.
- `slash_command_catalog`: custom slash commands need a PBX/TUI catalog endpoint
  before the web UI can render the same shortcut catalog.
- `joplin_advanced_note_flows`: the web UI creates scoped documents but does
  not expose browse, edit, log, copy, or sync flows in this pass.
- `pr_issue_mutations`: PR/issue prompt helpers are available, but mutation
  actions remain deferred to TUI or future PBX API safety policy.
- `events_stream_proxy`: `/events/pbx` is derived snapshot polling only; a later
  pass should proxy or subscribe to PBX `/v1/events/stream`.

## Troubleshooting

No agents in roster:

- Confirm the daemon URL and token with `/health`.
- Check `health.errors` in the PBX health panel.
- Verify the daemon exposes `GET /v1/agents`.

Direct tmux did not happen:

- Check the target fork is report-mode, same-host, and has a valid
  `tmux_pane_id`.
- Check the Direct tmux / Live Pane panel for a precise unavailable or ambiguous
  reason.
- Confirm direct mode has not been disabled or detached for that agent.
- Confirm `PBX_HOST_ID`, `AGENT_PBX_HOST_ID`, or `HOSTNAME` matches fork host
  metadata.
- Inspect the delivery result. Tmux failures are queued with a fallback summary.

Queue does not drain:

- The web UI does not poll as callers. For report-mode forks, send direct tmux
  or let the caller/TUI handle polling semantics. For nohup callers, confirm the
  caller process is running its explicit PBX polling loop.

Token visible in browser:

- This should not happen. `browser_safe_config()` only returns
  `token_configured`. If a response contains the raw token, treat it as a bug and
  stop serving the UI until fixed.
