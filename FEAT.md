# Feature Notes and Required Practices

## Golden Codex Exec Format (mandatory for PM/DEV agents)
- **Do not rely on `config.toml`**. Launch every `codex exec` process using the inline
  `-c` flags shown in `BUG.md` under “GOLDEN CODEX EXEC FORMAT FOR DEV / PM AGENTS”.
- Always include:
  - `model=gpt-5-codex`, `model_reasoning_effort=medium`
  - Project trust + network for the active repo:
    `projects."/home/m4xx3d0ut/git/core-dev-pm-chat-htmx".trust_level="trusted"`
    and `...network_access=true`
  - Sandbox: `--sandbox danger-full-access`
  - MCP task registry wiring entirely via `-c`:
    `mcp_servers.task_registry.command`, `args`, `cwd`,
    `startup_timeout_sec`, and env keys for `TASK_REGISTRY_API_BASE`,
    `TASK_REGISTRY_MCP_DEBUG`, `TASK_REGISTRY_MCP_RAW`,
    `TASK_REGISTRY_MCP_LOG`
- This pattern guarantees device auth + MCP tool availability; any code paths that
  seed or read `config.toml` must be considered legacy and removed/ignored.
  Prior examples in `server/app.py`, `config/codex_pm_config.toml`, and adapter
  env defaults are now obsolete.

## MCP tools protocol change (rmcp client)
- Recent Codex CLI (rmcp 0.8.5, Codex v0.60.1) shifted stdio startup behavior.
  The client now uses a stricter framing path and can hang before sending
  `initialize` if env or piping differs.
- Fix/workaround applied: use the golden exec command with explicit env and no
  stray stdout; verified logs show `initialize` + `tools/list` reaching
  `task_registry` and the server responding.
- Additional issue surfaced after the handshake: OpenAI now rejects MCP tool
  names that contain dots. Tool names must match `^[a-zA-Z0-9_-]+$`. Our
  `task_registry` tools were renamed accordingly (e.g., `pm_assign_task`,
  `dev_task_update`, `pm_confirm_task`, `task_registry_health`).
- Action: keep tool names underscore/dash only, and continue launching MCP
  servers via the golden inline config so the rmcp client reliably sends the
  initial frames.

## Migration checklist
- Update any launcher code (e.g., `tools/codex_local_adapter.py`,
  backend helpers) to emit the golden `codex exec ... -c ...` flags rather than
  writing `config.toml` or `CODEX_CONFIG_TOML_BASE64`.
- Remove docs and templates that instruct copying or editing `config.toml`;
  replace with the golden inline command.
- Verify MCP connectivity with `RUST_LOG=rmcp=trace,... codex exec ...` and
  confirm `mcp: task_registry ready` appears in logs.

---

---


# **NEXT STEPS**

Cool, this is a nice foundation already. Let’s wire it into a clearer “protocol” between PM and DEV so:

* DEV agents don’t sit there asking “what now?”
* PM has a clean, repeatable way to pull artifacts via `pm_copy_from_dev`.

I’ll lean on what you already have rather than inventing a whole new backend.

---

## 1. Canonical task lifecycle (using only what you already expose)

Let’s normalize the state machine around `dev_task_update` + `pm_assign_task` + `pm_confirm_task`:

**States (backend-side, implied):**

1. `unassigned` – task exists in registry but no DEV owner.
2. `assigned` – after `pm_assign_task`.
3. `in_progress` – after first `dev_task_update` with `status=in_progress`.
4. `blocked` – after `dev_task_update` with `status=blocked`.
5. `ready_for_review` – after `dev_task_update` with `status=ready_for_review`.
6. Terminal:

   * `done` / `failed` – from `dev_task_update`.
   * PLUS review resolution via `pm_confirm_task`:

     * `accepted`
     * `changes_requested`

You don’t even need to model all this internally right away, as long as the agents treat these as a contract.

### Expected transitions

* PM → DEV:

  * `unassigned` → `assigned` via `pm_assign_task`
* DEV → PM:

  * `assigned` → `in_progress` (`dev_task_update`)
  * `in_progress` → `blocked | ready_for_review | failed | done`
* PM → DEV (review loop):

  * After `ready_for_review`:

    * `pm_confirm_task(decision=accepted)` → task accepted
    * `pm_confirm_task(decision=changes_requested)` → PM uses *another* `pm_assign_task` on same `task_id` with updated instructions

---

## 2. “Why DEV gets stuck” and how to fix it with conventions

Right now, DEV agents probably:

* Ask free-form questions in chat when they’re missing info.
* Don’t consistently use `dev_task_update` to signal “blocked”.
* Don’t structure what they’re missing in a machine-parseable way.

You can fix this entirely with **behavioral rules + schemas on `dev_task_update`**, no new tools required.

### DEV-side rules

In the DEV system prompt:

1. **Never “wait for more info” silently.**

   * If you’re blocked, you *must* call `dev_task_update` with:

     * `status: "blocked"`
     * `summary`: a one-line, actionable blocker
     * `details`: bullet list of specific questions / decisions needed
2. **Prefer defaults over asking, when safe.**

   * If the spec is slightly ambiguous *but you can choose a safe default*, describe the default in `details` and proceed with `status=in_progress`.
3. **Heartbeat requirement.**

   * After any significant work chunk (e.g. file edits, tool usage), send `dev_task_update(status="in_progress", summary="…")` even if not blocked/done.
4. **Review-ready contract.**

   * When you believe work is reviewable, send `dev_task_update(status="ready_for_review", ...)` and **include precise references** in `evidence`.

Example **blocked** update:

```json
{
  "task_id": "task:3",
  "status": "blocked",
  "summary": "Need decision on error handling for missing config values.",
  "details": "- Option A: raise at startup if config is invalid.\n- Option B: use defaults and log warnings.\nI recommend Option A for backend services, but will follow PM's choice.",
  "actor_room": "dev1",
  "actor_kind": "dev_agent"
}
```

Example **in progress** heartbeat:

```json
{
  "task_id": "task:3",
  "status": "in_progress",
  "summary": "Implemented basic config loader with type checks.",
  "details": "Files touched:\n- src/config/loader.py\n- tests/config/test_loader.py\nPending: decide error handling strategy for missing values.",
  "actor_room": "dev1",
  "actor_kind": "dev_agent"
}
```

---

## 3. Making `pm_copy_from_dev` the standard “publish for review” path

You already have the primitive you want; we just need a **convention** that ties:

* DEV → tells PM what path(s) to copy
* PM → actually calls `pm_copy_from_dev`

### Evidence convention: “workspace_path”

Leverage the `evidence` array on `dev_task_update`:

* When a DEV agent thinks work is review-ready, they:

  * Set `status="ready_for_review"`
  * Include `evidence` entries of `type="workspace_path"` for anything the PM should copy.

Example:

```json
{
  "task_id": "task:7",
  "status": "ready_for_review",
  "summary": "Feature flag middleware implemented and unit-tested.",
  "details": "Implements per-request feature flags with override via header `X-Feature-Flags`.\n\nFiles:\n- src/middleware/feature_flags.py\n- tests/middleware/test_feature_flags.py",
  "actor_room": "dev",
  "actor_kind": "dev_agent",
  "evidence": [
    {
      "type": "workspace_path",
      "content": "src/middleware"
    },
    {
      "type": "workspace_path",
      "content": "tests/middleware/test_feature_flags.py"
    }
  ]
}
```

### PM-side behavior for review

In the PM system prompt:

1. When a task’s latest `dev_task_update.status == "ready_for_review"`:

   * For each `evidence` item with `type="workspace_path"`:

     * Call `pm_copy_from_dev`:

       ```json
       {
         "dev_room": "<actor_room from dev_task_update>",  // e.g. "dev" / "dev1"
         "source_path": "<content from evidence>",
         "dest_path": "review/task:7/<sanitized-path>",
         "overwrite": true
       }
       ```

   * After copying, run tests / integration / analysis in PM workspace.

   * Then call `pm_confirm_task` with `decision="accepted"` or `decision="changes_requested"` and notes.

This gives you a clean “default rsync flow”:

1. DEV says “ready_for_review” + paths.
2. PM copies those paths into its own workspace (namespaced per task).
3. PM runs local tests / integration.
4. PM confirms accept/changes.

---

## 4. Pattern for “changes requested” loop

When PM isn’t happy:

1. PM calls:

   ```json
   {
     "task_id": "task:7",
     "decision": "changes_requested",
     "notes": "Please add coverage for the case when the flag header is malformed, and document the header format in README.md.",
     "actor_room": "pm",
     "actor_kind": "pm_agent"
   }
   ```

2. **Immediately follow with** an updated `pm_assign_task` on the same `task_id`:

   ```json
   {
     "task_id": "task:7",
     "dev_agent_id": "dev",
     "instructions": "Address requested changes: add tests for malformed X-Feature-Flags header and document the header format in README.md.",
     "summary": "Add malformed-header tests and docs for X-Feature-Flags.",
     "pm_room": "pm"
   }
   ```

3. DEV agent treats this as “same task, new iteration” and goes back to `in_progress`.

This avoids DEV agents asking “what should I do now” because:

* The PM explicitly encodes the next action through `pm_assign_task`.
* DEV agents are told to **never** ask for “what next?”; they just follow the latest assignment or declare `done` / `blocked`.

---

## 5. Syncing non-review artifacts (manual testing, WIP)

Sometimes PM wants to pull WIP artifacts, not just review-ready ones.

Rather than adding new tools, define:

* **PM rule**: You *may* call `pm_copy_from_dev` preemptively for:

  * Any path the DEV mentions in `details` (e.g. “Files touched: …”).
  * Any path in a `blocked` update if you need to inspect partial work.

* **DEV rule**: when you describe files in `details`, use a consistent pattern:

  > `Files: src/..., tests/...`

This gives PM enough structure to decide when to sync even before `ready_for_review`.

---

## 6. Prompt-level tweaks (high impact, low code)

### DEV agent system prompt additions

Add something like:

* “You MUST represent your task progress and blockers via the `dev_task_update` MCP tool.”
* “If you are blocked by missing information or decisions, do not wait silently and do not ask open-ended questions. Instead:

  * Call `dev_task_update` with `status="blocked"`,
  * Provide a one-line `summary`,
  * And in `details`, list specific questions or options, plus your recommended default.”
* “When your work is ready for review, call `dev_task_update` with `status="ready_for_review"` and populate `evidence` with `type="workspace_path"` items for all relevant files or directories.”

### PM agent system prompt additions

* “Treat `dev_task_update` as the source of truth for task state.”
* “When you see `status="blocked"`, respond by:

  * Answering each question in `details`,
  * Then *optionally* updating the task via `pm_assign_task` with clarified instructions.”
* “When you see `status="ready_for_review"`, you should:

  * Use `pm_copy_from_dev` to sync all `workspace_path` evidence into your workspace under a task-specific folder,
  * Run tests/review,
  * Then call `pm_confirm_task` with `accepted` or `changes_requested`.”

---

## 7. Optional future extensions (if you want to grow the toolset later)

If you decide the conventions above aren’t enough, natural next tools would be:

1. **`dev_publish_artifacts`**

   * Wraps `pm_copy_from_dev` server-side so DEV can directly trigger “copy these paths to PM”.
2. **`task_get_state`**

   * Quick read of latest dev/pm signals for orchestration / dashboards.
3. **`pm_list_tasks_for_dev`**

   * PM can query open tasks for a given DEV agent.

But you can get a *lot* of mileage right now just by:

* Enforcing the state model,
* Structuring `dev_task_update` usage,
* Making `pm_copy_from_dev` the canonical review sync path.

---
