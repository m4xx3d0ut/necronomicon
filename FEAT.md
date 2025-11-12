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
