Here’s a concrete, end-to-end plan for the **Node + Codex SDK + SSE** approach, assuming:

* Codex is installed on the server
* You’re logged in with OAuth (`auth.json` present)
* Backend is **FastAPI**
* Frontend is **HTMX** (with SSE for streaming)

I’ll structure it like a project plan:

1. Overall architecture
2. Codex & auth setup
3. Node “codex-adapter” service
4. FastAPI integration (including SSE proxy)
5. HTMX UI wiring
6. Thread/session handling
7. Local dev vs prod deployment notes

---

## 1. Overall architecture

**Goal:** Your app never calls Codex CLI or proto directly. Instead:

* The **Node service** uses `@openai/codex-sdk` as a library.
* The SDK’s vendored Codex binary reuses the same CLI login (OAuth) via `~/.codex/auth.json` and `config.toml`.
* Node exposes **HTTP + SSE endpoints** that Python/HTMX can consume.

**Data flow (streaming path):**

1. Browser submits a message → FastAPI `/api/chat/send` (POST).
2. FastAPI resolves / creates a `conversation_id` and maps it to a `threadId`.
3. FastAPI opens an SSE stream to Node `/codex/message/stream` with `{ threadId, message }`.
4. Node:

   * resumes or starts a Codex thread via SDK
   * calls `thread.runStreamed(message, options)`
   * translates event stream → SSE
5. FastAPI forwards those SSE chunks to the browser (or the browser connects to Node SSE directly, if you prefer).

---

## 2. Codex & auth setup on the server

### 2.1 Install Codex CLI

On your server (same box where Node will run):

```bash
# Example, depends on platform
# See official docs for correct install method
curl -o codex.tar.gz "<codex-download-url>"
tar xzf codex.tar.gz
sudo mv codex /usr/local/bin
```

(Whatever you used before is fine; point is: `codex` is in `$PATH`.)

### 2.2 Log in with OAuth

As the user account that will run Node:

```bash
codex
```

* It’ll start the TUI and trigger a browser / magic-link flow.
* After login, you should have:

```bash
ls ~/.codex
# expect: config.toml, auth.json, maybe history.jsonl, etc.
```

This `auth.json` is what the **SDK’s binary** will reuse.

> If you can’t log in interactively on the server, log in on a workstation and copy the `~/.codex` directory to the server, then fix permissions.

### 2.3 Verify Codex works non-interactively

Quick smoke test, still as that user:

```bash
codex exec --no-tui -- "echo 'Codex is alive'"
```

Or any simple command/script. If that works, the auth + config are valid.

---

## 3. Node “codex-adapter” service

You’ll build a small Node project whose only job is to:

* Initialize the Codex SDK
* Offer:

  * `POST /codex/message` (non-streaming)
  * `POST /codex/message/stream` (SSE streaming)

### 3.1 Project scaffold

In a new directory (e.g. `codex-adapter`):

```bash
npm init -y
npm install @openai/codex-sdk express cors
```

Update `package.json`:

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

Create `src/index.js`:

```js
// src/index.js
import express from 'express';
import cors from 'cors';
import { Codex } from '@openai/codex-sdk';

const app = express();
app.use(cors());
app.use(express.json());

// 👇 No apiKey => use CLI-style auth from ~/.codex/auth.json
const codex = new Codex();

function getThreadId(thread) {
  return thread.id ?? thread.threadId ?? thread._id;
}

// Healthcheck
app.get('/health', (_req, res) => {
  res.json({ ok: true });
});

// Non-streaming endpoint (optional but handy)
app.post('/codex/message', async (req, res) => {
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
      result: {
        finalResponse: result.finalResponse,
        items: result.items,
      },
    });
  } catch (err) {
    console.error('Error in /codex/message', err);
    res.status(500).json({
      error: 'CODEX_MESSAGE_FAILED',
      message: err?.message ?? 'Unknown error',
    });
  }
});

// Streaming endpoint using SSE
app.post('/codex/message/stream', async (req, res) => {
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
      // simplest: forward raw Codex event object
      res.write(`data:${JSON.stringify(event)}\n\n`);
    }

    // Signal end of stream + send threadId back
    res.write(
      `event:done\ndata:${JSON.stringify({ threadId: getThreadId(thread) })}\n\n`
    );
    res.end();
  } catch (err) {
    console.error('Error in /codex/message/stream', err);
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

Run it:

```bash
npm run dev
# Check:
curl http://127.0.0.1:4000/health
```

---

## 4. FastAPI integration

FastAPI is your main “app server” that:

* Owns auth/users (even if single-user, it’s your entrypoint)
* Maps `conversation_id` ↔ `threadId`
* Provides the endpoints your HTMX pages hit
* (Optionally) proxies SSE between Node and the browser

### 4.1 Shared config

In FastAPI:

```python
CODEX_ADAPTER_URL = "http://127.0.0.1:4000"
```

And a simple mapping for now (single-user, in-memory):

```python
conversation_to_thread: dict[str, str] = {}
```

Later you can move this to SQLite / Postgres.

### 4.2 Non-streaming endpoint (simple “chat turn”)

Basic JSON API:

```python
from fastapi import FastAPI
from pydantic import BaseModel
import httpx

app = FastAPI()

class ChatRequest(BaseModel):
    conversation_id: str | None = None
    message: str

@app.post("/api/chat")
async def chat(req: ChatRequest):
    conv_id = req.conversation_id or "default"
    thread_id = conversation_to_thread.get(conv_id)

    async with httpx.AsyncClient(timeout=None) as client:
        r = await client.post(
            f"{CODEX_ADAPTER_URL}/codex/message",
            json={"threadId": thread_id, "message": req.message},
        )
        r.raise_for_status()
        data = r.json()

    new_thread_id = data["threadId"]
    conversation_to_thread[conv_id] = new_thread_id

    return {
      "conversation_id": conv_id,
      "thread_id": new_thread_id,
      "reply": data["result"]["finalResponse"],
    }
```

This is good for debugging and non-streaming experiments.

### 4.3 SSE proxy: FastAPI → Node → browser

You have two choices:

* **A.** HTMX / JS connects directly to Node SSE (`/codex/message/stream`) and uses FastAPI only for initial page rendering & mapping IDs.
* **B.** HTMX connects to **FastAPI SSE endpoint**, which internally proxies Node SSE.

Option B keeps everything behind FastAPI, so I’ll outline that.

```python
from fastapi import Request
from fastapi.responses import StreamingResponse
import httpx
import asyncio
import json

@app.post("/api/chat/stream")
async def chat_stream(req: Request):
    body = await req.json()
    conv_id = body.get("conversation_id") or "default"
    message = body["message"]

    thread_id = conversation_to_thread.get(conv_id)

    async def event_generator():
        async with httpx.AsyncClient(timeout=None) as client:
            async with client.stream(
                "POST",
                f"{CODEX_ADAPTER_URL}/codex/message/stream",
                json={"threadId": thread_id, "message": message},
            ) as r:
                async for line in r.aiter_lines():
                    if not line:
                        continue

                    # Node sends "data:{json}\n\n" and occasional "event:done" lines
                    if line.startswith("event:"):
                        # pass through event lines unchanged
                        yield line + "\n"
                        continue
                    if not line.startswith("data:"):
                        continue

                    # Optionally you could parse and re-shape here, but simplest
                    # is to forward it as-is
                    yield line + "\n"

        # when Node closes, FastAPI closes too

    return StreamingResponse(event_generator(), media_type="text/event-stream")
```

This gives you one endpoint:

* `POST /api/chat/stream` → SSE response

The browser can:

* Do a normal POST for “send message”
* Then open a separate SSE/EventSource pointing to that endpoint
  (or you can treat the POST itself as creating/returning the stream depending on your JS/HTMX strategy).

---

## 5. HTMX UI wiring

You can do this a few ways. Simplest pattern:

* Use **HTMX** for sending user messages (POST).
* Use a tiny JS snippet or htmx extension for SSE to handle streaming.

### 5.1 Basic HTML structure

Something like:

```html
<div id="chat">
  <div id="messages"></div>

  <form
    id="chat-form"
    hx-post="/api/chat"
    hx-trigger="submit"
    hx-target="#messages"
    hx-swap="beforeend"
  >
    <input type="hidden" name="conversation_id" value="default" />
    <textarea name="message" rows="3"></textarea>
    <button type="submit">Send</button>
  </form>
</div>
```

For **non-streaming** replies, `/api/chat` can render an HTML fragment for each new assistant bubble and HTMX will append it.

For **streaming**, you’ll want:

* A JS bit that, on form submit, creates a new “assistant message” container and then opens an SSE connection to `/api/chat/stream` and appends chunks.

Pseudo-code:

```html
<script>
  const form = document.getElementById("chat-form");
  const messagesDiv = document.getElementById("messages");

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const formData = new FormData(form);
    const message = formData.get("message");
    const convId = formData.get("conversation_id") || "default";

    // Render user message
    const userBubble = document.createElement("div");
    userBubble.className = "msg msg-user";
    userBubble.textContent = message;
    messagesDiv.appendChild(userBubble);

    // Prepare assistant bubble
    const asstBubble = document.createElement("div");
    asstBubble.className = "msg msg-assistant";
    messagesDiv.appendChild(asstBubble);

    // Clear input
    form.querySelector("textarea[name=message]").value = "";

    // Open SSE stream
    const controller = new AbortController();

    const response = await fetch("/api/chat/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        conversation_id: convId,
        message,
      }),
      signal: controller.signal,
    });

    // SSE over fetch (manual) – simple example:
    const reader = response.body.getReader();
    const decoder = new TextDecoder("utf-8");
    let buffer = "";

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });

      // Parse SSE-style "data:..." lines
      let idx;
      while ((idx = buffer.indexOf("\n\n")) >= 0) {
        const chunk = buffer.slice(0, idx);
        buffer = buffer.slice(idx + 2);

        const lines = chunk.split("\n");
        let dataLine = lines.find((l) => l.startsWith("data:"));
        if (!dataLine) continue;
        const payload = dataLine.slice("data:".length);

        // Node is sending raw Codex event objects; you can filter here
        try {
          const event = JSON.parse(payload);
          // naive: assume event has "delta" field for text chunk
          if (event.delta && event.delta.text) {
            asstBubble.textContent += event.delta.text;
          }
        } catch (e) {
          console.error("Bad SSE payload", e, payload);
        }
      }
    }
  });
</script>
```

That’s deliberately rough, but you get the idea:

* The “wire format” from Node is the raw Codex events. You’ll inspect what those look like in practice (e.g., `item.delta`, `assistant_message.delta`, etc.) and adjust the streaming renderer accordingly.

If you don’t want to hand-roll SSE parsing, you can instead:

* Expose a **GET** SSE endpoint (easier with `EventSource`), and
* Use POST to kick off the turn and return a token that the client then uses to open the `EventSource`.

But the key is: Node is already doing SSE; FastAPI can either proxy or you go direct.

---

## 6. Conversation & thread management

For a single-user system you can keep it minimal:

* Use one “default” conversation and one Codex thread, or
* Generate UUIDs for conversations and map them to `threadId`.

### 6.1 Mapping in FastAPI

We already had:

```python
conversation_to_thread: dict[str, str] = {}
```

On every response from Codex (in both non-streaming and streaming paths), you’ll see a `threadId`. Persist it:

* In the non-stream path we did:

```python
new_thread_id = data["threadId"]
conversation_to_thread[conv_id] = new_thread_id
```

* In the streaming path, you’ll get it from the Node `event:done` payload; you can have FastAPI parse that and update the mapping there, or store it in the Node adapter instead (e.g., by passing `conv_id` downstream).

For persistence across restarts:

* Replace the dict with a tiny SQLite table:

```sql
CREATE TABLE conversation_threads (
  conversation_id TEXT PRIMARY KEY,
  thread_id TEXT NOT NULL
);
```

And simple `SELECT/INSERT OR REPLACE` around it.

---

## 7. Local dev & deployment

### 7.1 Local dev stack

On your dev machine:

1. Install Codex CLI and log in (OAuth).

2. Run:

   ```bash
   cd codex-adapter
   npm run dev
   ```

3. Run FastAPI with uvicorn:

   ```bash
   uvicorn app:app --reload
   ```

4. Point the browser at FastAPI (e.g. `http://127.0.0.1:8000`) to load the HTMX UI.

Make sure `CODEX_ADAPTER_URL` in FastAPI is `http://127.0.0.1:4000`.

### 7.2 Production deployment

On the server:

* Ensure `.codex` directory (with `auth.json`) exists for the user that runs Node.
* Use systemd (or similar) to run:

  * `codex-adapter` Node service
  * FastAPI (uvicorn / gunicorn)
* Put a reverse proxy (nginx, Caddy, Traefik) in front of FastAPI only.
* Keep Node bound to `127.0.0.1:4000` (not internet-exposed).

Rough systemd units:

* `/etc/systemd/system/codex-adapter.service`
* `/etc/systemd/system/myapp-fastapi.service`

Both running as the same user whose `$HOME` has `~/.codex`.

---

If you’d like, I can next:

* Tighten up the SSE parsing by looking at actual Codex SDK event shapes (and map them to “clean” text deltas), or
* Turn the Node adapter into a tiny npm package with an exported `createCodexRouter()` that you can reuse in other projects.
