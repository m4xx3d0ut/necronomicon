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
- Adapter: REPO_ROOT, CODEX_BIN (default codex), CODEX_API_KEY, PORT, ADAPTER_ALLOW_REAL_APPLY, ADAPTER_ALLOW_COMMANDS, ADAPTER_DENY_COMMANDS.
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

# TODO 111325

# Task 1 Agent back end (codex)

Time for us to wire up OpenAI Codex as our first back end provider!  The Necronimicon host has a working install, already logged in, and has config.toml settings for the dirs in our Necro config.

One first start, we only have a PM chat by default.  Each PM, including the default, will need a little workspace of their own, we can assign this with PM_WORKDIRS in our .env and add it to our .env.example.  For the sake of dev, let's set it to a folder in repo root called local_pm_workdirs.  Each PM Agent will need a subfolder created in this dir, for our default PM chat the path will be "local_pm_workdirs/default", but any new PM agent we create will use the name we create it with as it's subfolder name with a datetime string automatically appended to it (but hidden in the UI).

When the DB is reset, these workdirs can be deleted as they are no longer associated with valid agents or they can be retained for audit, add an env var that keeps/dels them with make reset-db calls and document it.

when the default PM is created the flow will look like this from repo root:
- mkdir local_pm_workdirs/default (if it doesn't exist)
- init a git repo in the workdir with default settings, the agent will use git commits to track it's work progress over time and for historical refs
- the codex backend provides the codex interface in the workdir
  - when we chat with the PM, our chats go to the agent and responses stream back, as if we were using codex cli in the repo
  - we must passthrough all codex "/" commnads to the chat msg input when "provider" is set to "Codex" (Diff from the "Echo" example and "OpenAI" backend, which will use the OpenAI API directly in upcoming feature)
  - start codex bakcend with equivalent flags for "--search --full-auto"
  - utilize host system codex auth token if possible, it is valid

when a DEV agent is create, it uses the CWD of the current project focused in FILES, this is where the codex agent backend must run from:
- similar to PM, passthrough "/" commands, start with default flags, and use host auth token if possible

there may be many flags for codex CLI/SDK we are unaware of that may be useful, review them and report what might be useful, document here in full.

addt info:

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
