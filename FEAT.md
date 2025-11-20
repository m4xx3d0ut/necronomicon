Yeah, this is exactly the kind of thing that gets way saner once you move from “magic strings in text” to structured actions.

Let me propose a concrete protocol you can actually wire into an MCP server + Codex, starting from what you already have.

---

## 1. Shift the mental model: “task state machine”, not just “done tokens”

Right now:

* PM reads spec → assigns tasks (implicitly via text)
* DEV works
* DEV *hopefully* emits `[task:N] done` and some summary
* PM parses that pattern from free text and decides what’s next

Problems you’re already seeing in the logs:

* DEV keeps working after “done” events
* Multiple `done` events (closing channel, retries, etc.)
* No clear representation of “blocked”, “partially done”, “tests failing”, etc.
* PM has to infer state from prose instead of data

Let’s make the backend the source of truth, via explicit task state:

**Task states (minimal but useful):**

* `pending` – exists in spec, not yet given to any DEV
* `in_progress` – a DEV is actively working
* `blocked` – DEV can’t proceed; needs PM input
* `ready_for_review` – DEV thinks they’re done and wants PM to validate
* `done` – PM has accepted the work

Once you have this, your tools become “state transitions” instead of “please parse my string for `[task:1] done`”.

---

## 2. Minimal tool set that maps to what you described

You suggested:

* `task_complete`
* `addt_instruct`

I’d keep that spirit, but make the tools slightly more structured:

### 2.1. `pm.assign_task`

**Who calls it:** PM agent
**What it does:** Moves a task from `pending` → `in_progress` and binds it to a DEV.

```jsonc
{
  "name": "pm.assign_task",
  "description": "Assign a spec task to a DEV agent and start work.",
  "input_schema": {
    "type": "object",
    "properties": {
      "task_id": { "type": "string" },         // from spec / PM parsing
      "dev_agent_id": { "type": "string" },    // tag or room name: "dev0"
      "summary": { "type": "string" },         // short high-level description
      "instructions": { "type": "string" }     // concrete instructions for this DEV
    },
    "required": ["task_id", "dev_agent_id", "instructions"]
  }
}
```

On the orchestrator side, this tool is where you actually:

* record `task_id -> dev_agent_id -> state=in_progress`
* send a message into `dev0` with the instructions

This replaces “PM tells DEV what to do in free text only”.

---

### 2.2. `dev.task_update` (covers both “done” and “need more instructions”)

Rather than two separate tools, I’d strongly recommend a single DEV-facing tool with a **status enum**. That gives you:

* “I’m done”
* “I’m blocked, please help”
* “I ran into failing tests”
* “I’m just checkpointing progress”

**Who calls it:** DEV agent

```jsonc
{
  "name": "dev.task_update",
  "description": "Report progress or completion status for a task the DEV is working on.",
  "input_schema": {
    "type": "object",
    "properties": {
      "task_id": { "type": "string" },

      "status": {
        "type": "string",
        "enum": [
          "in_progress",       // optional heartbeat
          "blocked",           // needs PM guidance
          "ready_for_review",  // DEV thinks it's complete
          "done",              // (optional) if you allow DEV to hard-complete
          "failed"             // can't complete, technical or other failure
        ]
      },

      "summary": {
        "type": "string",
        "description": "One-line summary of what changed or what is needed."
      },

      "details": {
        "type": "string",
        "description": "Longer explanation, e.g. error logs, commands run, or why blocked."
      },

      "evidence": {
        "type": "array",
        "items": {
          "type": "object",
          "properties": {
            "type": { "type": "string" },  // e.g. 'pytest_output', 'diff', 'log'
            "content": { "type": "string" }
          },
          "required": ["type", "content"]
        }
      }
    },
    "required": ["task_id", "status", "summary"]
  }
}
```

This gives you:

* **Your `task_complete`** as `status: "ready_for_review"`
* **Your `addt_instruct`** as `status: "blocked"`

Example calls:

> DEV thinks they’re done but tests are failing and wants review:

```json
{
  "task_id": "task:1",
  "status": "ready_for_review",
  "summary": "Implemented request logging middleware and tests.",
  "details": "Tests for request logging are failing due to AsyncClient signature changes; see pytest output.",
  "evidence": [
    {
      "type": "pytest_output",
      "content": "FAILED tests/server/test_request_logging.py::test_health_request_logged..."
    }
  ]
}
```

> DEV is blocked by weird repo state (the thing in your log):

```json
{
  "task_id": "task:1",
  "status": "blocked",
  "summary": "Repo contents changed unexpectedly; stopping to avoid overwriting user work.",
  "details": "I saw new files like fastapi_app/app.py and server/app.py appear after initial scan. Not sure if I should refactor them or keep the original fastapi_app/middleware.py structure."
}
```

On the backend/MCP server:

* You record the update on the task.
* You notify the PM agent (e.g., send a message into `pm0` summarizing status).
* You can enforce policy (e.g. only one active `ready_for_review` per task).

---

### 2.3. Optional: `pm.confirm_task`

If you want to distinguish “DEV thinks done” from “PM agrees it’s done”:

```jsonc
{
  "name": "pm.confirm_task",
  "description": "Mark a task as accepted or rejected after PM review.",
  "input_schema": {
    "type": "object",
    "properties": {
      "task_id": { "type": "string" },
      "decision": { "type": "string", "enum": ["accepted", "changes_requested"] },
      "notes": { "type": "string" }
    },
    "required": ["task_id", "decision"]
  }
}
```

But you can also implement this as just another `dev.task_update` call **initiated by PM** (“status: done”), depending on how strict you want to be.

---

## 3. How this replaces your current behavior

### 3.1. Adjusted system prompts

#### DEV

Instead of relying on `[task:N] done`:

```text
You are a focused DEV agent working directly in the repo.

- You receive tasks with a stable identifier like "task:1".
- As you work, you MUST use the `dev.task_update` tool to report progress:
  - Use `status="in_progress"` for intermediate updates when it’s helpful.
  - Use `status="blocked"` when you cannot proceed and need PM guidance; include what you tried and relevant errors.
  - Use `status="ready_for_review"` when you believe the task is complete and tests have been run.

When you send `status="ready_for_review"`, include a one-line summary in the `summary` field and any relevant logs or diffs in `evidence`.
Do not ask what to do when the spec already states the work; proceed unless blocked by errors.
```

No more `[task:N] done` string parsing; done-ness is a field.

#### PM

```text
You are the PM orchestrator.

- Interpret Run Spec blocks to create and assign tasks via `pm.assign_task`.
- Expect DEV agents to report their status using `dev.task_update`.
- When you receive `status="blocked"`, inspect the DEV’s evidence and respond with clear, concise instructions. If needed, re-assign or split tasks.
- When you receive `status="ready_for_review"`, validate work (e.g., by running tests via tools you have) and, if acceptable, finalize the task (e.g. via `pm.confirm_task`).
- Keep tasks flowing; do not let work stall if you have enough information to decide.
```

Your earlier “if missing `[task:N] done` prompt once then advance with best effort” logic becomes “if status updates are missing, nudge or infer from context”, but via structured tools.

---

## 4. How this maps onto your MCP / Codex setup

### 4.1. MCP server responsibilities

Your “task MCP server” can be tiny:

* Hosts the tools:

  * `pm.assign_task`
  * `dev.task_update`
  * `pm.confirm_task` (optional)
* Keeps an in-memory or persistent map:

```text
tasks: {
  "task:1": {
    state: "in_progress" | "blocked" | "ready_for_review" | "done",
    assignee: "dev0",
    history: [...list of updates...],
    spec_snippet: "...from your markdown spec..."
  },
  ...
}
```

* Emits events or calls an internal callback to route messages:

  * When `pm.assign_task` called → send instructions into `devX` room.
  * When `dev.task_update` called → update state + notify PM room.

Because Codex can talk to MCP, you don’t need to change how you spawn agents – just give both PM and DEV agents access to the same MCP tools and identify themselves via their room tags (`dev0`, `pm0`, etc.).

---

## 5. Handling the issues shown in your log

From the snippet, key behavior:

* DEV writes a PLAN.md, Makefile, tests, etc.
* Runs tests → errors (`ModuleNotFoundError: server.app`, AsyncClient signature change, trio missing).
* Notices unexpected files and stops, but still sends multiple `done` events and “pausing” reasoning.

With the new tool protocol, that timeline would look more like:

1. **Start of work**

   PM:

   ```json
   {
     "tool": "pm.assign_task",
     "arguments": {
       "task_id": "task:1",
       "dev_agent_id": "dev0",
       "summary": "FastAPI middleware + auth stub",
       "instructions": "Implement request logging middleware, auth stub, and ensure tests in the spec file pass."
     }
   }
   ```

2. **DEV hits environment issues / unexpected files**

   Instead of `done` + prose, DEV calls:

   ```json
   {
     "tool": "dev.task_update",
     "arguments": {
       "task_id": "task:1",
       "status": "blocked",
       "summary": "Unexpected untracked files appeared; unclear which structure to normalize.",
       "details": "Files like fastapi_app/app.py and server/app.py showed up after initial scan; unsure whether to fold everything into fastapi_app or keep server/ as boundary.",
       "evidence": [
         {
           "type": "command_output",
           "content": "git status --short\n?? .gitignore\n?? AGENTS.md\n?? Makefile\n?? PLAN.md\n?? README.md\n?? fastapi_app/\n?? pyproject.toml\n?? requirements-dev.txt\n?? requirements.txt\n?? server/\n?? tests/\n"
         }
       ]
     }
   }
   ```

3. **PM responds**

   PM receives that update, inspects evidence, then:

   * clarifies expected layout,
   * maybe runs tests via its own tools to see current failure mode,
   * re-issues instructions with `pm.assign_task` or a plain message.

No more “I sent `done` but I’m actually blocked” confusion – the backend state says `blocked`, not `done`.

---

## 6. Edge cases & guardrails

A few practical details you’ll probably want:

1. **Idempotency & double-calls**

   * Store a monotonic `update_seq` per task.
   * If you get repeated `dev.task_update` payloads with the same `task_id` and identical content, treat as idempotent.

2. **One active task per DEV (optional)**

   * In `pm.assign_task`, backend can enforce that each DEV has at most one `in_progress` task unless explicitly overridden.

3. **Validation hooks**

   * When PM receives `status="ready_for_review"`, you can have the PM *call another MCP tool* to run tests or diff/format checks before `pm.confirm_task`.

4. **Automatic fallbacks**

   * If DEV never calls `dev.task_update` but emits plain text like `[task:1] done`, you can keep a compatibility layer that parses it and synthesizes a `dev.task_update` on the backend.

   That helps you migrate gradually.

---

## 7. Quick summary of what to actually implement next

If you want a concrete checklist:

1. **Implement MCP server** with:

   * `pm.assign_task`
   * `dev.task_update`
   * (optional) `pm.confirm_task`

2. **Wire Codex / orchestrator** so that:

   * PM & DEV agents both have access to those tools.
   * Tool calls result in messages being routed between rooms.

3. **Update system prompts** for PM and DEV to:

   * Stop talking about `[task:N] done` tokens.
   * Require `dev.task_update` for state changes.
   * Require `pm.assign_task` for starting work.

4. **Add a tiny UI/log view** (even just console) that shows:

   ```text
   task:1 [ready_for_review] by dev0 @ 2025-11-19T02:20Z
   summary: Implemented request logging middleware and auth stub.
   ```

   That will make debugging behavior like in your snippet *much* easier.

If you want, I can sketch the exact JSON schema file for that MCP server or a minimal Python implementation of it next.

---

## 8. Implementation plan for structured PM/DEV task management

**Phase 0 – Discovery & instrumentation (1-2 days)**

- Inventory current Codex orchestration flow, confirm which components (MCP server, Codex CLI, HTMX UI) must ingest the new task state machine.
- Capture real transcripts covering happy-path, blocked, and flaky runs to baseline pain points and acceptance criteria.
- Define success metrics (e.g., % of state transitions performed via tools, mean time in `blocked`).

**Phase 1 – Task registry & schemas (2-3 days)**

- Create a dedicated module (e.g., `server/task_registry.py`) that stores task metadata, state, assignee, history, and timestamps; plan for pluggable persistence (start in-memory, gate switch to SQLite/Postgres).
- Codify a canonical JSON Schema document shared by MCP (`config/mcp/task-tools.schema.json`) so PM/DEV agents, UI, and tests operate from the same contract.
- Implement state transition validation, including allowed edges, idempotent dedupe, and conflict handling (e.g., prevent double `in_progress` per DEV unless override flag set).

**Phase 2 – MCP tools & backend logic (3-4 days)**

- Expose `pm.assign_task`, `dev.task_update`, and `pm.confirm_task` as MCP tools backed by the registry; enforce auth/role guards and comprehensive error messages for invalid transitions.
- Add structured evidence attachment support (type/content, optional blob IDs for large logs) with storage quotas and redaction hooks.
- Emit events (webhooks or internal pub/sub) after each transition so orchestrator, HTMX UI, and logs stay in sync.

**Phase 3 – Agent prompt & orchestrator updates (2 days)**

- Rewrite PM/DEV system prompts per Section 3 so tools are mandatory; include guardrails for heartbeat cadence, blocking etiquette, and review expectations.
- Update Codex orchestrator to block messages that try to close tasks without corresponding tool calls (fall back to compatibility shim that synthesizes tool calls when legacy `[task:N] done` tokens appear).
- Record PM acknowledgements through `pm.confirm_task` (or orchestrator-triggered `dev.task_update` with `status="done"`) to maintain an authoritative audit trail.

**Phase 4 – Observability & UI (2-3 days)**

- Extend HTMX frontend with a `/tasks` pane showing per-task timeline, current state badge, assigned agent, and latest summary; use SSE to live-update rows.
- Build debug tooling (`make task-log`, `python tools/print_task_history.py`) to dump registry contents for triage.
- Add alerts (Slack/webhook) when tasks sit in `blocked` beyond SLA or when a DEV posts `failed`.

**Phase 5 – Testing & rollout (2 days)**

- Mirror the new flows in `tests/server/` (task registry unit tests, MCP tool contract tests via pytest) and `tests/web/` (HTMX view, SSE updates via Playwright/Vitest).
- Create scripted smoke scenarios (`make smoke-tasks`) that simulate PM assigning, DEV updating, PM confirming, plus negative cases (double assignment, invalid transitions).
- Stage rollout: enable structured tools for internal agents only, monitor metrics, then retire legacy `[task:N] done` parsing once success criteria met.

**Risks & mitigations**

- **Agent drift:** enforce prompt snippets plus automated lint that fails PRs lacking tool references; add CI test ensuring prompts mention `dev.task_update`.
- **State desync:** single source of truth in task registry with optimistic locking; orchestrator never mutates task state locally.
- **Evidence bloat:** cap evidence payload size, store large artifacts in `var/attachments/` with references in history.
- **Human override:** provide manual admin CLI (`python tools/task_admin.py set-state --force ...`) for emergency corrections, logged and broadcast to PM/DEV agents.
