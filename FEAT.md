You basically want:

> “I’m logged into Codex with my **ChatGPT Pro account** (device auth → `~/.codex/auth.json`). How do I turn that into a **local chat server** my frontend can talk to, *without* ever touching an API key?”

That’s doable. The clean path with global `codex-cli` 0.42.0 is:

> **Use the CLI once to do device auth → let the Codex SDK (or `codex mcp-server`) reuse `~/.codex/auth.json` → expose a tiny local HTTP/SSE API for your chat UI.**

I’ll lay it out step-by-step and flag the two viable integration options.

---

## 1. Core idea: device auth lives in `~/.codex/auth.json`

With global Codex CLI 0.42.0:

1. You run:

   ```bash
   codex        # or: codex login
   ```

2. The CLI opens a browser / magic link and logs you into your ChatGPT Pro account.

3. On success it writes credentials into:

   * `~/.codex/config.toml` (settings)
   * `~/.codex/auth.json` (tokens / workspace info)

All other Codex subcommands (`codex exec`, `codex mcp-server`, etc.) and the vendored Codex binary used by the SDK **reuse those exact files** when you *don’t* give an explicit API key.

So the auth story is:

* **You never see an API key.**
* Everything that runs as that user with the right `$HOME` / `$CODEX_HOME` can talk to OpenAI using your **Pro account device auth**.

---

## 2. Two ways to expose “Codex chat” locally

For a single-user box you control, you have two sane options:

### Option A (recommended): Node + `@openai/codex-sdk` + SSE

* Use the **Codex SDK** in Node.
* Construct `new Codex()` **without** `apiKey`.
* The SDK’s bundled binary uses `~/.codex/auth.json` for auth.
* Your Node “adapter” exposes `/chat` and `/chat/stream` to your frontend.

### Option B (more advanced): `codex mcp-server` as an MCP tool

* Run `codex mcp-server` as a stdio MCP server (also using `auth.json`).
* Write a local MCP **host** (Node or Python) that talks MCP over stdio.
* Expose that host’s own HTTP/SSE API to your frontend.

Option B is nice if you’re already all-in on MCP. For “I just want chat with Codex” Option A is simpler and more direct.

I’ll detail Option A, then briefly show how Option B hooks in.

---

## 3. One-time CLI device auth (global codex-cli 0.42.0)

Do this once as the **same OS user** that will run your Node backend:

```bash
codex
# or: codex login
```

Walk through the browser login with your ChatGPT Pro account.

Verify:

```bash
ls ~/.codex
# You should see: config.toml  auth.json  history.jsonl  (and maybe more)

codex login status
# Should report you're authenticated with your ChatGPT account
```

From this point, any Codex process (CLI, SDK’s vendored binary, `codex mcp-server`) run as this user will reuse `~/.codex/auth.json`.

If you need to run Node as a different user or inside Docker, just:

* Copy `~/.codex` into that user / container, and/or
* Set `CODEX_HOME=/path/to/.codex` in the environment.

---

## 4. Option A: Node + Codex SDK + SSE (uses `auth.json`)

### 4.1. Create the Node “codex-adapter” project

```bash
mkdir codex-adapter
cd codex-adapter
npm init -y
npm install @openai/codex-sdk express cors
```

`package.json`:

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
    "express": "^4.19.2"
  }
}
```

### 4.2. Use device auth by *omitting* `apiKey`

Create `src/index.js`:

```js
// src/index.js
import express from 'express';
import cors from 'cors';
import { Codex } from '@openai/codex-sdk';

const app = express();
app.use(cors());
app.use(express.json());

// 👇 Crucial part: NO apiKey here.
// This tells the vendored Codex binary to use ~/.codex/auth.json.
const codex = new Codex();

function getThreadId(thread) {
  return thread.id ?? thread.threadId ?? thread._id;
}

// Healthcheck
app.get('/health', (_req, res) => {
  res.json({ ok: true });
});

// Non-streaming chat (useful for testing)
app.post('/chat', async (req, res) => {
  try {
    const { threadId, message, options } = req.body || {};
    if (!message || !message.trim()) {
      return res.status(400).json({ error: 'MISSING_MESSAGE' });
    }

    const thread = threadId
      ? codex.resumeThread(threadId)
      : codex.startThread();

    const result = await thread.run(message, options || {});

    res.json({
      threadId: getThreadId(thread),
      reply: result.finalResponse,
      items: result.items,
    });
  } catch (err) {
    console.error('Error in /chat', err);
    res.status(500).json({
      error: 'CODEX_CHAT_FAILED',
      message: err?.message ?? 'Unknown error',
    });
  }
});

// Streaming chat via SSE
app.post('/chat/stream', async (req, res) => {
  try {
    const { threadId, message, options } = req.body || {};
    if (!message || !message.trim()) {
      res.status(400).end();
      return;
    }

    const thread = threadId
      ? codex.resumeThread(threadId)
      : codex.startThread();

    // SSE headers
    res.setHeader('Content-Type', 'text/event-stream');
    res.setHeader('Cache-Control', 'no-cache');
    res.setHeader('Connection', 'keep-alive');

    const { events } = await thread.runStreamed(message, options || {});

    for await (const event of events) {
      // For now, just pipe events raw and let the client pick what it wants
      res.write(`data:${JSON.stringify(event)}\n\n`);
    }

    res.write(
      `event:done\ndata:${JSON.stringify({ threadId: getThreadId(thread) })}\n\n`
    );
    res.end();
  } catch (err) {
    console.error('Error in /chat/stream', err);
    res.write(
      `event:error\ndata:${JSON.stringify({ error: err?.message ?? 'Unknown error' })}\n\n`
    );
    res.end();
  }
});

const port = process.env.CODEX_ADAPTER_PORT || 4000;
app.listen(port, () => {
  console.log(`codex-adapter listening on http://127.0.0.1:${port}`);
});
```

Run it as the same user that did `codex login`:

```bash
npm run dev
curl http://127.0.0.1:4000/health
```

At this point you have:

* An **HTTP API** on `localhost:4000` that proxies to Codex.
* All Codex calls are authenticated via **device auth in `~/.codex/auth.json`**, no API key in sight.

### 4.3. Local frontend / FastAPI talking to the adapter

Then you have two flavors for the frontend:

#### a) Frontend ↔ Node directly

* Make your HTMX/JS talk straight to `http://127.0.0.1:4000/chat` and `/chat/stream`.
* You can serve your HTML from Node, or use a static server.

Example non-stream call from JS:

```js
const res = await fetch("/chat", {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify({ threadId, message }),
});
const data = await res.json();
// data.threadId, data.reply
```

Streaming via `/chat/stream` with the `fetch + ReadableStream` pattern I showed earlier, or by adding a GET SSE endpoint if you prefer `EventSource`.

#### b) Frontend ↔ FastAPI ↔ Node (cleaner if you already have Python stack)

* FastAPI exposes `/api/chat` and `/api/chat/stream`.
* FastAPI internally calls the Node adapter on `localhost:4000`.
* HTMX only ever sees the Python endpoints.

Either way, the Node layer remains the only place that actually knows about Codex SDK. Auth is entirely through `~/.codex/auth.json`.

---

## 5. Option B: `codex mcp-server` path (if you want Codex as an MCP tool)

If you’d rather not pull in the SDK and you *do* want to lean into MCP:

1. Make sure `codex` works and is logged in (as above).

2. Run:

   ```bash
   codex mcp-server
   ```

   That starts Codex as an MCP server over stdio, again using `~/.codex/auth.json`.

3. Write a small **MCP host** in Node or Python that:

   * Spawns `codex mcp-server` as a child process.
   * Speaks the MCP protocol over stdin/stdout (or reuse an existing MCP library).
   * Exposes its own HTTP/SSE `/chat` endpoints that:

     * Call the `codex` tool to start a conversation.
     * Call `codex-reply` to continue with a given `conversationId`.

This is more work than the SDK route, but it’s the same auth story: as long as `codex` is logged in with device auth and can reach OpenAI, `codex mcp-server` will happily use those credentials.

---

## 6. Sanity checks / gotchas

A few things to double-check in your environment:

* **User & HOME**
  The Node process must run as the user that owns `~/.codex`, or you must set:

  ```bash
  CODEX_HOME=/path/to/.codex
  ```

* **Network / DNS**
  Your earlier DNS error (`Temporary failure in name resolution`) means the environment itself couldn’t resolve `api.openai.com`. No config or auth can fix that; the host/container must have working DNS before Codex (CLI or SDK) will function.

* **No API key leaks**
  You never pass an `apiKey` to `new Codex()`; all auth flows through `auth.json`. That satisfies “must work with a user Pro account with device auth, no API key.”

---

If you want, I can next sketch *exactly* how to parse the streaming `events` from `thread.runStreamed` into a clean “assistant text tokens” stream, so your HTMX UI shows the answer as it types.


---


You’re already in the right ballpark with **codex-cli 0.42.0** — that’s new enough for everything we’ve been talking about:

* Device auth via `codex` / `codex login` → **`~/.codex/auth.json`**
* `codex mcp-server` for MCP
* The Node **`@openai/codex-sdk`** that can reuse the same auth/config
* Streaming via `thread.runStreamed(...)` in the SDK

So:

* **Minimum recommended CLI version:**
  👉 **`codex` 0.42.0 or newer**

* **SDK version:**
  👉 Whatever the latest `@openai/codex-sdk` on npm is (e.g. `^0.5x.x`), installed in your Node sidecar.

Those 0.4x+ builds are where:

* The unified config (`~/.codex/config.toml` + `auth.json`) is stable
* MCP server (`codex mcp-server`) is present
* The SDK’s vendored binary behavior matches the CLI features we’re using

So for your “single user, device auth, local chat frontend” plan, **staying on codex-cli 0.42.0 (or bumping to the latest 0.4x)** is exactly what you want. No need to downgrade or change major tracks.
