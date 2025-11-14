# FEAT: Starlette + HTMX Chat with Codex Adapter (PM/Dev)

Scope (MVP)
- Two-pane chat (PM, Dev) with SSE streaming, file browser/snippet insertion, unified timeline (messages + events), and Codex CLI integration via a Node sidecar.
- Non‑goals (v1): multi-tenant auth, complex orchestration, full RBAC.

Architecture
- Backend: Starlette (Python 3.10+) on Uvicorn. SSE via StreamingResponse; in-proc async broker for fanout.
- Frontend: HTMX server-rendered templates; Material dark styling; SSE client for token/event rendering.
- Codex: Node codex-adapter (CLI/SDK). Python calls POST /codex/tasks and re-streams GET /codex/events/:id.
- Storage: SQLite (var/data.db) for messages/events; JSONL file appends for transcripts (compat & debugging).
- Security: Basic auth (env), per-path/IP rate limit, CORS.
- Infra: docker-compose app + adapter; Make targets; pre-commit (black, ruff).

Key Features (Implemented)
- Chat API: POST /chat/{room} enqueues, background streaming; GET /events/{room} SSE with heartbeats.
- HTMX UI: live dual panes; token aggregation in a growing bubble; patch bubbles with diff highlighting; tool events grouped (start/end) with elapsed time and collapsible logs; error toast.
- File browser: lazy HTMX tree; inject file snippet to PM/Dev input via OOB swap.
- Timeline: initial render of last items (chronological); “Load older” pagination with remaining count and disabled end-state; “Clear history”.
- Codex adapter: CLI execution (CODEX_BIN/CODEX_API_KEY), /codex/version check; offline fallbacks (/open file streaming, /apply simulated patch + summary); event shaping (token, patch, log, tool, error, done); allow/deny command filters; REPO_ROOT enforced.
- PM Orchestrator: upload Markdown → extract tasks (OpenAI or fallback) → auto-dispatch to Dev with “[task:N] done” reminder; strict acks; auto-retry up to pm_max_retry; Tasks UI with Mark Done/Retry/Failed/Reopen, Dispatch next, progress bar, CSV export; Admin controls and visibility; optional webhook (summary/failure).

Endpoints
- App:
  - GET /, GET /ui/tree, GET /ui/snippet, POST /ui/send/{room}
  - POST /chat/{room}, GET /events/{room}
  - GET /ui/history/{room}/messages (timeline chunk), POST /ui/clear/{room}
  - POST /ui/apply/{room} (simulate by default; forwards to adapter if APPLY_REAL=1)
  - POST /ui/provider/{room} (Echo/OpenAI per-room selection)
  - GET /login (form), POST /login (sets cookie session), POST /logout
  - PM Orchestrator: POST /ui/upload/pm, GET /ui/tasks/{room}, POST /ui/task/status, POST /ui/task/dispatch, GET /ui/tasks/{room}/export, GET /ui/task/output/{task_id}, POST /ui/tasks/clear/{room}, POST /ui/tasks/reopen_latest/{room}, POST /ui/tasks/reopen_failed/{room}, GET /tasks (dashboard)
- Adapter:
  - GET /codex/version, POST /codex/tasks {command} → {id}, GET /codex/events/{id} (SSE)

Configuration
- Server: BASIC_AUTH_USER/PASS, RATE_LIMIT_PER_MIN, CORS_ALLOW_ORIGINS, DB_PATH, CODEX_ADAPTER_URL, DEBUG, APPLY_REAL, PROVIDER, OPENAI_API_KEY, OPENAI_MODEL, OPENAI_BASE_URL, PM_AGENT_MODE, PM_MAX_RETRY, WEBHOOK_URL.
- Adapter: REPO_ROOT, CODEX_BIN (default codex), CODEX_API_KEY, PORT, ADAPTER_ALLOW_REAL_APPLY, ADAPTER_ALLOW_ALL, ADAPTER_ALLOW_COMMANDS, ADAPTER_DENY_COMMANDS.
- Compose: infra/docker-compose.yml; example env in config/.env.example.

Dev Commands
- make setup; make dev (app), make dev-codex (adapter); make test; make fmt; make hooks; make compose-up.

Milestones (Next)
1) Real “apply” (guarded): optional APPLY_REAL=1 routes UI Apply to adapter /codex/tasks with /apply payload; explicit banner when enabled.
2) Providers: add OpenAI/Gemini/VLLM adapters behind Provider; room-level provider selection.
3) Auth polish: session cookie + login form; per-room access toggle.
4) Persistence polish: WAL, pruning, rotate transcripts; export/import.
5) UI polish: readable timestamps, copy-as-/apply, diff syntax colors.
6) MCP (v1.1): config in config/mcp/, basic tool call from PM & Dev.

Acceptance Criteria (MVP)
- SSE streams reliably; timeline restores on refresh; “Load older” and “Clear” behave; basic auth optional via env; Codex CLI verified via /codex/version or graceful fallback; patch and tool events render clearly.

Risks & Mitigations
- CLI availability: show banner + toast on error; provide offline fallbacks.
- SSE flakiness in tests: use broker-level tests; keep one-shot SSE tests skipped.
- Command safety: adapter uses REPO_ROOT guard; UI apply is simulated by default.

Open Questions
- Real apply defaults and safeguards? (allow-list of files, review gate)
- Default provider + model set, and where to surface it in UI?
- Persist tool run stdout/stderr in DB or only summarize?

---

Cool, let’s turn this little `codex-adapter` into a real “Codex connector” backend for a chat UI.

Right now you’ve just got a bare package:

```json
{
  "name": "codex-adapter",
  "version": "0.1.0",
  "private": true,
  "type": "module",
  "scripts": {
    "dev": "node --watch ./src/index.js",
    "start": "node ./src/index.js"
  },
  "dependencies": {},
  "devDependencies": {}
}
```

I’ll walk through:

1. What “Codex connector” actually means in practice
2. The dependencies you want
3. A minimal but solid HTTP API for your chat frontend
4. How to wire Codex SDK into that API
5. Notes on streaming, state, and security

---

## 1. What we’re actually building

There isn’t an npm package literally called “codex-connector”. In the Codex ecosystem you have:

* **Codex CLI:** `@openai/codex` – the global CLI (`codex` command) ([npm][1])
* **Codex SDK:** `@openai/codex-sdk` – TypeScript/JS library for programmatically controlling Codex from Node ([OpenAI Developers][2])
* **ChatGPT Codex Connector (GitHub App):** a GitHub app, not a node lib ([GitHub][3])

For a backend that a chat UI can talk to, **the Codex SDK is what you want**. It lets you:

* Start/resume Codex threads
* Run tasks on those threads
* Get the final response + event stream (for streaming UIs) ([OpenAI Developers][2])

So your “codex connector” node package will really be:

> A small HTTP/WebSocket service that wraps `@openai/codex-sdk` behind a chat-style API.

---

## 2. Update `package.json`

Let’s give it the basics: Express, CORS, dotenv, and the Codex SDK.

```json
{
  "name": "codex-adapter",
  "version": "0.1.0",
  "private": true,
  "type": "module",
  "scripts": {
    "dev": "node --watch ./src/index.js",
    "start": "node ./src/index.js"
  },
  "dependencies": {
    "@openai/codex-sdk": "^0.53.0",
    "cors": "^2.8.5",
    "dotenv": "^16.4.5",
    "express": "^4.19.2"
  }
}
```

Install:

```bash
npm install
```

> Codex SDK expects Node 18+ and is meant to run server-side. ([OpenAI Developers][2])

You’ll also want a `.env`:

```bash
OPENAI_API_KEY=sk-...
PORT=3001
```

(.env must be in `.gitignore`.)

---

## 3. High-level API design for the chat frontend

Let’s keep the backend HTTP layer simple and stateless-ish:

### Endpoints

1. **POST `/api/codex/start`**

   * Starts a new Codex thread.
   * Request (optional metadata for you, not Codex):

   ```json
   {
     "initialPrompt": "optional, can be a system-style message",
     "options": {
       "sandboxPolicy": "read-only"
     }
   }
   ```

   * Response:

   ```json
   {
     "threadId": "codex-thread-id",
     "result": {
       "finalResponse": "optional initial response text",
       "items": [ /* Codex items array */ ]
     }
   }
   ```

2. **POST `/api/codex/message`**

   * Send a user message into an existing thread.
   * Request:

   ```json
   {
     "threadId": "codex-thread-id",
     "message": "User's latest message",
     "options": {
       "approvalMode": "on-request",
       "sandboxPolicy": "read-only",
       "workingDirectory": "/path/to/repo"
     }
   }
   ```

   * Response:

   ```json
   {
     "threadId": "codex-thread-id",
     "result": {
       "finalResponse": "Assistant response for this turn",
       "items": [ /* full Codex turn items */ ]
     }
   }
   ```

Your chat UI:

* Stores `threadId` on first response
* Sends it back for every subsequent turn
* Renders `result.finalResponse` as the assistant message; you can dig deeper into items later for richer UI (file diffs, tool calls, etc.) ([OpenAI Developers][2])

---

## 4. Wiring up Codex SDK in `src/index.js`

Create `src/index.js` (ESM):

```js
// src/index.js
import 'dotenv/config';
import express from 'express';
import cors from 'cors';
import { Codex } from '@openai/codex-sdk';

const app = express();
app.use(cors());
app.use(express.json());

const port = process.env.PORT || 3001;

// --- Codex client -------------------------------------------------

const codex = new Codex({
  apiKey: process.env.OPENAI_API_KEY,
  // Optional: if you're proxying via a gateway like Helicone, you can also set baseUrl here :contentReference[oaicite:6]{index=6}
  // baseUrl: "https://ai-gateway.helicone.ai/v1",
});

// Helper: run a turn on an existing or new thread
async function runCodexTurn({ thread, prompt, options = {} }) {
  // options can include sandboxPolicy, workingDirectory, approvalMode, etc. :contentReference[oaicite:7]{index=7}
  const result = await thread.run(prompt, options);

  return {
    finalResponse: result.finalResponse,
    items: result.items,
  };
}

// --- Routes -------------------------------------------------------

// Healthcheck
app.get('/health', (_req, res) => {
  res.json({ ok: true });
});

// Start a new Codex thread (optionally with an initial turn)
app.post('/api/codex/start', async (req, res) => {
  try {
    const { initialPrompt, options } = req.body || {};

    const thread = codex.startThread();
    // NOTE: the thread object exposes an identifier you can persist
    // e.g. thread.id (inspect the object or TypeScript types to confirm exact field)
    const threadId = thread.id ?? thread.threadId ?? undefined;

    let resultPayload = null;

    if (initialPrompt && initialPrompt.trim().length > 0) {
      resultPayload = await runCodexTurn({
        thread,
        prompt: initialPrompt,
        options,
      });
    }

    res.json({
      threadId,
      result: resultPayload,
    });
  } catch (err) {
    console.error('Error in /api/codex/start', err);
    res.status(500).json({
      error: 'CODEx_START_FAILED',
      message: err?.message ?? 'Unknown error',
    });
  }
});

// Send a message into an existing thread
app.post('/api/codex/message', async (req, res) => {
  try {
    const { threadId, message, options } = req.body || {};

    if (!threadId) {
      return res.status(400).json({ error: 'MISSING_THREAD_ID' });
    }
    if (!message || !message.trim()) {
      return res.status(400).json({ error: 'MISSING_MESSAGE' });
    }

    // Rehydrate the thread from ID
    const thread = codex.resumeThread(threadId);

    const resultPayload = await runCodexTurn({
      thread,
      prompt: message,
      options,
    });

    res.json({
      threadId,
      result: resultPayload,
    });
  } catch (err) {
    console.error('Error in /api/codex/message', err);
    res.status(500).json({
      error: 'CODEX_MESSAGE_FAILED',
      message: err?.message ?? 'Unknown error',
    });
  }
});

// -----------------------------------------------------------------

app.listen(port, () => {
  console.log(`codex-adapter listening on http://localhost:${port}`);
});
```

A few key bits here:

* `new Codex({ apiKey: process.env.OPENAI_API_KEY })` matches typical SDK usage patterns. ([Zenn][4])
* `startThread()` gives you a fresh thread; `resumeThread(threadId)` lets you continue a conversation. ([OpenAI Developers][2])
* `thread.run(prompt, options)` executes a turn and returns `{ finalResponse, items, ... }`. ([Zenn][4])

You’ll want to `console.log(thread)` once while experimenting to confirm the exact property name for the ID on the thread object — SDK docs show `resumeThread(threadId)`, so something is exposed. ([OpenAI Developers][2])

---

## 5. Streaming support (for a nicer chat UI)

Codex SDK supports **streaming events** via `runStreamed` ([OpenAI Developers][2]). For a chat frontend you could:

* Upgrade `/api/codex/message` to a WebSocket
* Or expose an SSE endpoint like `/api/codex/message/stream`

Skeleton with SSE:

```js
app.post('/api/codex/message/stream', async (req, res) => {
  const { threadId, message, options } = req.body || {};
  if (!threadId || !message) {
    return res.status(400).end();
  }

  const thread = codex.resumeThread(threadId);

  res.setHeader('Content-Type', 'text/event-stream');
  res.setHeader('Cache-Control', 'no-cache');
  res.setHeader('Connection', 'keep-alive');

  try {
    const { events } = await thread.runStreamed(message, options);

    for await (const event of events) {
      // You can filter for item.completed events with assistant_message
      res.write(`data: ${JSON.stringify(event)}\n\n`);
    }

    res.write('event: done\ndata: {}\n\n');
    res.end();
  } catch (err) {
    console.error('Streaming error', err);
    res.write(
      `event: error\ndata: ${JSON.stringify({
        error: err?.message ?? 'Unknown error',
      })}\n\n`,
    );
    res.end();
  }
});
```

Frontend can then:

* Open a fetch to this endpoint
* Parse `EventSource` events
* Build up the assistant reply as `item.completed` events arrive.

---

## 6. State, repos, and security

A few deeper points worth keeping in mind:

### 6.1 Thread state & persistence

* You don’t need to persist all Codex state yourself — Codex threads are first-class and can be resumed by ID. ([OpenAI Developers][2])

* Your “session state” for the chat UI can just be:

  ```json
  {
    "conversationId": "...",
    "codexThreadId": "..."
  }
  ```

* Store that in your own DB keyed by user / workspace / channel if you want to restore conversations later.

### 6.2 Codex is repo-aware

Codex is primarily a **coding agent**:

* It expects to run in / against a real project (via CLI / local env or remote “cloud” environment). ([OpenAI Developers][2])
* In SDK you can:

  * specify `workingDirectory` to point it at a local repo
  * control sandbox policy: `read-only`, `workspace-write`, `danger-full-access` ([OpenAI Developers][2])

If your chat interface is more like “talk to Codex about a repo” than pure general chat, you’ll want:

* A way for the **user to choose which repo / project** the thread is attached to.
* Your backend to set `workingDirectory` consistently for that thread.

### 6.3 Auth & tenancy

Options:

* Single-tenant internal tool:

  * Store a single `OPENAI_API_KEY` in backend env and call `new Codex({ apiKey })`.

* Multi-tenant / per-user Codex usage:

  * You **don’t** want client-side code holding the key.
  * Instead, have user link their OpenAI account on your backend and store their key / token encrypted, then inject the right `apiKey` per request when creating your `Codex` instance.

The SDK is happy as long as `apiKey` resolves to a valid OpenAI key. ([Zenn][4])

### 6.4 Guardrails

You can add a couple of “safe defaults” in `runCodexTurn`:

* Default `sandboxPolicy: "read-only"` so Codex can’t mutate things unless you opt in.
* Require special flags / roles before allowing `"workspace-write"` or `"danger-full-access"` modes. ([OpenAI Developers][2])

---

If you want, next step I can:

* Refine this into a small npm-publishable package (`codex-adapter`) that exports an Express router or a function to mount into any HTTP server, **or**
* Sketch the frontend wiring (React hook) that talks to `/api/codex/*` and manages `threadId` + streaming.

[1]: https://www.npmjs.com/package/%40openai/codex?utm_source=chatgpt.com "openai/codex"
[2]: https://developers.openai.com/codex/sdk/ "Codex SDK"
[3]: https://github.com/apps/chatgpt-codex-connector?utm_source=chatgpt.com "GitHub Apps - ChatGPT Codex Connector"
[4]: https://zenn.dev/taka000/articles/d164d55f6828a2?utm_source=chatgpt.com "Codex CLI 完全ガイド: Codex TypeScript SDK 活用"

---

## Codex Provider Backend Status Report (2025-11-14)

### Components & Responsibilities
- `server/app.py` is the control tower for provider selection. `_enqueue_message` routes every slash command (`/foo`) to Codex regardless of the room’s configured provider, and auto-wraps plain text as `/chat …` when the room provider is `codex`. Agent working directories are pulled from the DB and sanitized via `_resolve_agent_path`/`safe_path`, ensuring Codex only runs inside declared repo roots (plus the PM workspaces created in `server/workspaces.py`).
- `server/codex_client.py` keeps a single `httpx.AsyncClient` pointed at `CODEX_ADAPTER_URL` (default `http://localhost:8787`). `start_task` posts `{command, room, path}` to `/codex/tasks` and mirrors `path` into `cwd`, while `stream_events` consumes the adapter’s SSE feed and yields decoded JSON events.
- `codex-adapter/src/index.js` is a Node HTTP sidecar that enforces `REPO_ROOT`/`CODEX_ALLOWED_ROOTS`, injects CLI flags (`CODEX_FLAGS`, default `--search --full-auto` plus `--experimental-json` unless disabled), pulls host tokens/API keys from `~/.codex/auth.json` (or `.config/codex/token`) and exports them as `CODEX_API_KEY`/`CODEX_AUTH_TOKEN`, then spawns `codex exec --json …`. It buffers events per task, exposes `POST /codex/tasks`, `GET /codex/events/{id}` (SSE), and `GET /codex/version`, and provides offline shims for `/open` (stream file contents) and `/apply` (simulate stats) when `ADAPTER_ALLOW_REAL_APPLY` is `0`.
 - `FEATURE_CODEX_MCP=1` switches the backend to the new OpenAI Agents SDK path: `server/codex_mcp.py` launches `codex mcp` with managed sandbox/network approvals, `server/codex_sdk.py` streams Codex MCP events through Agents `Runner.run_streamed`, and `server/codex_client.get_codex_client()` swaps the provider at runtime so Starlette reuses the same publishing flow.
  - `server/codex_auth.ensure_openai_credentials()` mirrors the host CLI session by reading `~/.codex/auth.json` (or `CODEX_AUTH_JSON`) and setting `OPENAI_API_KEY`/`OPENAI_ORG_ID` for the Agents SDK, so operators don’t have to paste API keys when they’ve already run `codex auth login` on the machine.
  - Because Codex CLI logins default to OAuth tokens that lack API scopes, operators must run `codex auth login --api-key sk-...` (or provide `OPENAI_API_KEY`) once so the key is persisted in `auth.json`. If the key is missing we emit a descriptive error back to the room instead of making a failing API call.
- UI integration lives in `web/templates/partials/_pane.html` and `web/static/app.js`: every pane exposes a provider dropdown (`echo`, `openai`, `codex`) plus a **Codex Auth** button. Pressing the button hits `POST /ui/codex/auth/login` which runs `codex auth login` inside the backend process, streams stdout/stderr back to that pane, and gates concurrent logins with `_CODEX_LOGIN_LOCK`.
- Tooling glue: `tools/dev.sh` boots uvicorn and the adapter together (exporting `REPO_ROOT` before `npm run dev`), `make dev-codex` starts just the adapter, and `.env.example` documents all Codex-specific knobs (adapter URL/port, CLI binary, token path, allow/deny lists, PM workdir pruning, etc.).

### Execution Flow & Runtime Behaviors
- Message ingress (`POST /chat/{room}` or HTMX form) lands in `_enqueue_message`. After transcript logging it decides between Codex and the fallback provider. For Codex, it spawns `_run_codex` (fire-and-forget) that calls `CodexClient.start_task`, publishes an acknowledgement log event (`codex: /verb → task …`), and then relays the adapter’s SSE events (`token`, `log`, `patch`, `error`, `done`) back onto the room broadcast channel.
- `server/workspaces.ensure_pm_workspace` provisions `PM_WORKDIRS` (default `local_pm_workdirs/`) with per-room git repos, so Codex always has a concrete filesystem context. DEV agents reuse their configured path (default `.`). The adapter’s workdir sanitizer mirrors these values and refuses to run commands outside the allowlist, emitting a “workdir sanitized …” log if it had to clamp a request.
- The adapter’s `TaskManager` buffers every event so late subscribers (e.g., when the UI reconnects) replay the full stream. Event shaping normalizes Codex CLI JSON into a smaller vocabulary: chunk/stream events become `token`, CLI tool phases become `tool`, exit codes >0 become `error`, and aggregated token usage is summarized into human-readable `log` entries.
- `/ui/apply/{room}` defaults to in-app simulation (patch bubble + stats) but forwards to Codex when `APPLY_REAL=1`, mirroring the same `start_task`/`stream_events` path. Real apply also requires `ADAPTER_ALLOW_REAL_APPLY=1` on the adapter for symmetry.
- Adapter health is surfaced in the UI header via a synchronous `GET /codex/version` probe during `ui_index`. Failures just mark the badge as “down”; the rest of the UI still works with echo/OpenAI providers.

### Configuration, Auth, and Operational Tooling
- `.env.example` captures every Codex knob: adapter URL/port, CLI flags, token path, allowed slash verbs, PM workspace pruning, and the `BROWSER=/bin/true` recommendation so `codex auth login` stays headless. `Makefile`’s `reset-db` also respects `PM_WORKDIRS_PRUNE_ON_RESET` so workspaces can persist for audit trails.
- Provider selection is persisted per room via `POST /ui/provider/{room}` and stored in SQLite (`server.db`). Tests ensure that selecting `codex` sticks and that codex slash commands still route even when the provider is something else.
- Auth: the Codex Auth button simply relays the local CLI login. There is no multi-user token management yet; the adapter either inherits the host CLI login or uses `CODEX_API_KEY/CODEX_AUTH_TOKEN` injected via env.

### Test & Observability Coverage
- `tests/test_app_enqueue.py` verifies that slash commands call `CodexClient`, plain text is coerced into `/chat …`, and Codex event streams deliver `done` back to the broker.
- `tests/test_codex_client_parse.py` exercises both `start_task` payloads (ensuring `path` mirrors into `cwd`) and SSE parsing robustness.
- `tests/test_codex_bridge.py` (and the skipped-but-documented `test_codex_bridge_patch.py`) ensure the ASGI app routes `/chat/{room}` through Codex and relays patch events. `tests/test_pm_agent_forward.py` covers PM forwarding into DEV when Codex is the transport. `tests/test_provider_select.py` and `tests/test_pm_workdirs.py` round out configuration persistence and workspace guarantees.
- There are currently no automated tests inside `codex-adapter/`; its behavior is validated indirectly through the Python tests’ mocked client. Logging is limited to console output plus the SSE payloads, so we rely on UI visibility rather than metrics/traces.

### Gaps, Risks, and Recommended Next Steps
- The adapter still shells out to the Codex CLI; the ambitious Express/SDK plan sketched earlier in this file (`@openai/codex-sdk`, `/api/codex/*` endpoints, thread management) has not been implemented. Migrating the adapter to the SDK (or layering SDK support alongside the CLI path) remains the largest feature gap.
- `package.json` lists no dependencies even though the future design anticipates `express`, `cors`, `dotenv`, and the Codex SDK. Today’s server relies solely on Node core modules, so `npm install` is effectively a no-op. Decide whether to keep this minimal CLI shim or adopt the richer SDK stack and update the manifest accordingly.
- `TaskManager` never prunes completed tasks, so long-lived adapter processes will leak memory as buffers accumulate. We should add eviction (time- or count-based) once we retain transcripts elsewhere.
- Real `/apply` execution is double-gated (`APPLY_REAL` + `ADAPTER_ALLOW_REAL_APPLY`) but there is no UI banner yet warning users when real apply is on, nor an allowlist for touched paths. That was part of Milestone #1 and still needs to land.
- Observability gaps: there is no structured logging/metrics for Codex latency, exit codes, or token usage beyond the per-room log stream. Exposing Prometheus-style counters or at least rotating adapter logs would help production readiness.
- Multi-tenant auth & provider settings remain global. Future OpenAI/Gemini/VLLM providers will need the same room-level plumbing Codex already enjoys; factoring the Codex client into a generic provider interface will simplify that work.

In short, the CLI-based Codex provider works end-to-end today (commands flow from the UI to the adapter, events stream back, PM/DEV workdirs are enforced, and auth/login UX is in place). The next phase is to align the adapter with the documented SDK design, shore up memory/observability guardrails, and flesh out automated coverage on the Node side so regressions in slash-command handling or SSE shaping are caught early.

## Codex SDK + MCP Integration Plan

### Reality Check
- We **are not** currently initializing Codex CLI as an MCP server. The existing Node adapter shells out to `codex exec` per request and manually reshapes stdout/stderr into SSE events. It never calls `codex mcp` or the Agents SDK, so we miss the streamed, tool-aware workflow and traceability described in the official integration guide. citeturn0search0

### Target Architecture
1. **Persistent Codex MCP server** – Launch `npx codex mcp` (or `codex mcp-server`) inside a managed process (`codex-mcp` service) and expose it over STDIO using `agents.mcp.MCPServerStdio`. This keeps Codex warm, reuses approval policies, and exposes the standardized `codex` / `codex-reply` tools. citeturn0search0turn0search2
2. **Agents SDK bridge** – Add a Python sidecar (now `server/codex_sdk.py`) that embeds the OpenAI Agents SDK (`openai-agents` package). It will:
   - Maintain per-room Runner instances (or pooled sessions) tied to MCP server handles.
   - Forward UI prompts as `Agent` inputs, translating `/` commands into structured tool invocations instead of raw CLI strings.
   - Stream responses back via the existing `_publish_event` broker by relaying SDK event hooks.
3. **Session + trace management** – Store the Codex thread IDs / MCP session handles in SQLite so reconnects continue the same Codex conversation and so we can surface trace URLs in the UI headers.
4. **Adapter retirement** – Once the SDK bridge is stable, deprecate the Node `codex-adapter` (or repurpose it to run the MCP process supervisor). All HTTP touchpoints (`/codex/tasks`, `/codex/events/:id`) will move to native Starlette routes backed by the Agents SDK stream to simplify deployment.

### Implementation Steps
1. **Introduce SDK dependencies**
   - Add `openai`, `openai-agents`, and `python-dotenv` to `pyproject.toml`; pin Node `codex` CLI version in `package.json` for reproducibility.
   - Extend `.env.example` with `AGENTS_DEFAULT_MODEL`, `CODEX_MCP_CMD`, and `CODEX_MCP_APPROVAL_POLICY` so operators can tweak sandbox policies (`workspace-write`, `danger-full-access`, etc.). citeturn0search0
2. **MCP Supervisor**
   - `server/codex_mcp.py` spawns `codex mcp` via `MCPServerStdio`, injects managed config derived from `CODEX_MCP_*` env vars (sandbox, approval, network, edit permissions), and reuses a singleton so the server stays warm between requests.
   - Support env overrides for extra MCP servers (docs/wiki) per the Model Context Protocol guide. citeturn0search2
3. **Agents SDK Bridge**
   - Implement `CodexAgentSession` class that wraps an Agents SDK `Agent` + `Runner`. It should accept `provider_mode` (PM vs DEV), workspace path, and context metadata.
   - Provide `async stream(message, context)` that yields normalized events (token/log/tool/patch) by tapping the SDK’s event stream. Map `codex()` tool deltas to our SSE format.
   - Ensure `/` commands become structured instructions (e.g., `/open file` → send prompt instructing Codex to run `open` tool) or extend the Agents SDK prompt template so slash commands still behave predictably while respecting MCP guardrails.
4. **Server integration**
   - Replace `get_codex_client()` usage with the new bridge. `_enqueue_message` will acquire a session and call `session.stream(...)` instead of posting to the adapter.
   - Keep `/ui/codex/auth/login` but update messaging to reflect MCP usage (e.g., “ensure `codex mcp` can authenticate”).
5. **Streaming + SSE**
   - Implement a converter that maps Agents SDK events to our UI schema:
     - `agent.tool.start/end` → `tool` events
     - `agent.output.delta` → `token`
     - file writes reported by Codex → `patch` (diff) or `log` with metadata
   - Emit trace links (URLs returned by the SDK) as clickable log entries so PM/Dev panes can jump into the OpenAI Traces dashboard. citeturn0search0
6. **Testing**
   - Add integration tests that spin up a fake MCP server (or patch `MCPServerStdio`) to assert that `/chat/{room}` flows through the Agents SDK.
   - Unit-test session caching, workspace enforcement, and failure handling (e.g., MCP server crash).
7. **Migration & Rollout**
   - Ship behind `FEATURE_CODEX_MCP=1`. When enabled, bypass the Node adapter; otherwise fall back to the legacy CLI proxy for safety.
   - Update `tools/dev.sh` to start the MCP supervisor (or skip when feature flag off).
   - Document operator runbooks in `README.md` and `config/.env.example`.

### Open Questions
1. **Multi-agent orchestration** – Do we expose the full multi-agent pipeline (PM/Designer/Frontend/Backend/Tester) described in the Agents SDK guide, or stick to a single “Dev Agent” persona per pane and let the UI orchestrate tasks? citeturn0search0

ANSWER: Yes, we will need to start with 2 agent types, the PM and DEV agents, but we will need to be able to easily add more (Eventually from the UI)


2. **Approval policy UX** – How will users flip between `read-only`, `workspace-write`, or `danger-full-access` sandboxes from the UI? Should this ride on existing “Apply real” banners or new controls?

ANSWER: When running in Codex provider mode, approval policy should be handled by the Codex "/approvals" slash command assuming this is available in SDK.  WE MUST SUPPORT AND PASS THROUGH TO MSG INPUT (SO THEY AUTOCOMPLETE AND HINT IN THE MSG INPUT) ALL AVAILABLE SLASH COMMANDS, the codex CLI uses them and we must verify we can in the sdk.

3. **Trace retention & privacy** – Are OpenAI trace URLs safe to embed directly in the UI, or do we gate them via backend auth middleware?

Safe for UI at this point.

Once this plan is implemented, the app will align with the official MCP/Agents SDK workflow: Codex stays resident as a server, the Agents SDK manages conversations, and our UI simply becomes a thin layer over a standards-based connector.
