Multi-Agent Run Spec & PM Fanout Plan
Date: 2025-11-18

Objective
- Let a single PM input (Run Spec upload or multi-line chat) address multiple
  DEV/TEST agents, run their tasks in parallel queues, and stream results back
  into the PM pane. Preserve today’s single-agent flow as the default.

User Stories
- PM uploads a Run Spec with blocks for DEV0 (FastAPI) and TEST1 (Node). Tasks
  are dispatched to each agent; PM watches interleaved streams and can rerun
  failed items.
- PM types a multi-line message: "DEV1: /status\nTEST1: /status" and receives
  two status replies, each tagged by agent, inside the PM chat stream.
- After all agent blocks finish, PM runs the final INTEG TEST block that pulls
  artifacts from multiple repos (e.g., Node client dropped into FastAPI server)
  and reports the outcome.

Run Spec Format & Validation
- Blocks delimited by "---"; each block must start with a level-1 heading of
  the form "# <LABEL>: <title>" (LABEL matches an agent label like DEV0/TEST1).
- Subtasks use nested headings under the block (##, ###, ####). We will flatten
  them but retain a `path` field such as "DEV0/REQ/Happy path" for clarity.
- The final block must be "# INTEG TEST" or "# INTEGRATION TEST"; reject/flag
  specs where this block is missing or not last.
- Optional repo hints in the title: "# DEV0: FastAPI Middleware [repo=api]" and
  optional dependencies: "Depends: DEV0" inside the block ancestor text.

Parsing & Normalization
- Build a dedicated parser (no LLM) that splits on "---", validates headings,
  and returns structured blocks: `{label, title, repo_hint, tasks[]}` where each
  task has `{seq, title, detail, path, depends_on_labels}`.
- Keep a fallback simple heading splitter for legacy single-agent specs; store
  `source_schema` on the run to gate behaviors.

Agent Mapping & Multi-Repo Support
- Map LABEL -> agent room via `agents.label` (case-insensitive). If not found
  but `repo_hint` provided, auto-seed a DEV agent by calling
  `ensure_dev_agents_for_paths([repo_hint])` inside the PM workspace. Otherwise
  pause after parsing and show a small UI to let the user pick an existing dev
  room or path per label before dispatching.
- Store resolved `target_room` and `target_path` on tasks for routing and for
  safe artifact copy later.
- Restriction: repo hints must point to an already-mapped DEV agent CWD (or its
  workspace-mapped path). Specs that reference unmapped or external paths are
  rejected with a prompt to map the repo first.

Task Storage & Scheduling Changes
- Add columns to `tasks`: `agent_label`, `target_room`, `target_path`,
  `block_seq`, `parent_path`, `depends_on` (JSON list of task IDs or labels),
  `source_schema`. Write a migration helper that is idempotent for existing DBs.
- Replace the single `pm_active`/`pm_active_task` flags with a per-room run
  context: `pm_run_active`, `pm_active_blocks` (JSON map label->task_id), and a
  dedicated `integration_block_id` to gate the final step.
- Dispatch policy: one in-flight task per target_room; if a room finishes its
  queue, move to the next block. Integration block can dispatch only after all
  other blocks are `done` (not `failed`).

PM Chat Fanout (multi-line to many agents)
- Detect multi-line messages where each non-empty line matches
  "^([A-Z0-9_-]+):\s+(.*)$". For each match, send the command to the mapped
  agent room; ignore/leave the remaining PM text untouched if any line does not
  match the pattern to avoid false positives.
- Execution: fan out concurrently but stream responses back to the PM room with
  a prepended label tag (e.g., "[DEV1] …"). Ensure SSE events preserve order per
  agent while allowing interleaving across agents.
- Error handling: if a label is unknown, return a PM-pane warning and skip that
  line; do not block other lines.

Integration Test Block
- Treat the final block as tasks assigned to the PM room (target_room="pm") **when the "#" starts with "PM" (this doesn't have to be the PM label, just indicates that the PM running it should action it).
- Enforce dependency: integration tasks are locked until all non-integration
  tasks reach `done`. If any upstream task is `failed`, prompt the PM to rerun
  or explicitly override before unlocking the integration block.
- Provide a helper to pull artifacts from other agent workspaces into the PM
  workspace (e.g., copy `repos/node-client/dist` into `repos/fastapi/app/static`)
  using `server.fs.safe_path` guards. Record copies in a per-run manifest and
  surface it in the integration task detail.

UI/UX Updates
- Run Spec upload: after parsing, show the detected agent blocks, repo hints,
  and mapping dropdowns. Require confirmation before seeding tasks.
- Tasks accordion: add agent label badges, filter by agent, and show whether a
  task came from integration block. Display `target_path` for context.
- PM chat: when a multi-line fanout is detected, show a small summary row (e.g.,
  "Sent 2 lines to DEV1, TEST1") before the streamed replies arrive.

APIs & Backend Hooks
- New endpoint to preview a Run Spec parse (returns structured blocks) so UI can
  render the mapping step without creating tasks yet.
- Extend `/chat/pm` to run the multi-line fanout path before the existing
  `/to-dev` forwarding logic; reuse the same enqueue_message helper to preserve
  tooling/sandbox context.

Testing Plan
- Parser unit tests covering valid/invalid specs, integration-block ordering,
  repo hints, and dependency extraction.
- PM chat fanout tests (ASGI): multi-line parse, unknown label warning, mixed
  normal + fanout text, and SSE ordering per agent.
- Migration tests for new `tasks` columns and backward compatibility with old
  DB files.
- Integration-style test: simulate a Run Spec with DEV/TEST + final integration
  block and assert dispatch order plus lock/unlock behavior.

Rollout & Migration
- Add migration helper invoked on startup; log when new columns are added.
- Keep legacy single-agent behavior when no agent labels are present; default
  to `dev` room to avoid breaking existing specs and chat flows.
- Document the new Run Spec format and PM chat fanout usage in README and the
  Run Spec modal helper text.

Open Questions
- Do we allow more than one parallel task per agent, or keep the current single
  in-flight rule? (Plan assumes one for now.)
- Should integration block tasks be allowed to dispatch to a dedicated TEST
  agent instead of PM when the run provides one?
