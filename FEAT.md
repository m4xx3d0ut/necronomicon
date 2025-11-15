# Feature Plan — PM↔DEV Orchestration, Addressing, and UX

This document tracks near‑term features to improve collaboration between the PM pane and DEV agents, including task creation, review loops, and addressable messages.

Goals
- Address DEV by name: Allow “DEV: <instruction>” in PM to forward directly to the active DEV room.
- One‑off tasks: Add a `/task` command to create and dispatch a single task without uploading a spec.
- PM auto‑review loop: PM monitors DEV replies for the active task and issues follow‑ups until the task is complete; marks done when satisfied.
- Clear task lifecycle: Show in‑progress, retries, completion acknowledgment, summary.
- Safe workspaces: Ensure DEV CWDs live under the PM workdir (CODEX_HOME) via deterministic mounts.

Out of scope (for this iteration)
- Multi‑DEV routing or explicit room selection in a single command.
- Non‑HTMX front‑end or multi‑user auth.

User Stories
- As a PM, I can type “DEV: run tests” and see the instruction appear in the DEV chat.
- As a PM, I can type `/task "Add /task command" "Implement parsing and dispatch"` and have the task created, dispatched, tracked, and summarized.
- As a PM, I see a blinking indicator while the agent is working and the final reply at the end of each turn.

Design Notes
- Addressing is parsed in the PM agent: messages starting with `DEV:` (case‑insensitive) are forwarded to the DEV room as PM‑agent messages.
- The `/task` command runs server‑side (no network dependency) and reuses the orchestrator to dispatch and track completion via `[task:N]` markers.
- DEV agent workspaces are mounted within `local_pm_workdirs/.../repos/<alias>` and inherit config from the PM workdir; adapter sandbox allows these paths.

Acceptance Criteria
- Addressing: “DEV: …” in PM forwards to DEV; if no DEV exists, PM shows a hint to add one.
- `/task`: Creates a new task (title/detail), marks PM orchestrator active, dispatches to DEV, and expects a `[task:N] done` acknowledgment to complete.
- Auto‑review: PM classifies DEV replies and sends follow‑ups until completion (phase 2; behind a flag).
- UI: Tasks pane reflects in‑progress/done/retry; agent reply bubble remains last; blinking indicator shows while running.

Rollout Plan
1) Addressing + `/task` (this PR)
2) Auto‑review loop (PM_AGENT_MODE=openai or feature flag)
3) Enhanced UI controls (manual mark done/retry buttons)

Test Plan
- Unit: command parsing, task creation, and DEV addressing.
- E2E (sim): Orchestrator flow with echo provider; verify dispatch and completion marker handling.
