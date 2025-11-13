# Core Dev/PM Chat (Starlette + HTMX + Codex Adapter)

A minimal, streaming chat UI with two panes (PM and Dev), a file browser, and a Codex CLI sidecar. The app uses Starlette + HTMX; events stream over SSE. Room history is stored in SQLite and rendered on load with infinite-back scroll.

Quickstart
- Local (simulation mode):
  - make setup
  - make dev (app on :8000)
  - make dev-codex (adapter on :8787)
  - make kill (cleanup lingering dev services if a port is stuck)
  - Open http://localhost:8000
- Docker Compose (app + adapter):
  - make compose-up

Make Targets
- make setup — create venv, install deps, install git hooks
- make dev — run Starlette app with reload on :8000
- make dev-codex — run Node adapter on :8787
- make kill — stop lingering uvicorn/node dev processes (uses BACKEND_PORT)
- make test — run pytest with coverage
- make fmt — format Python via Black
- make lint — run Ruff checks
- make hooks — run pre-commit across repo
- make compose-up / make compose-down — Docker compose
- make reset-db — delete `var/data.db` and any stored transcripts; restarts will re-create the default PM agent

PM Orchestrator (Markdown → Tasks → Dev)
- In the PM pane, click “Run Spec” to upload a `.md` file. The PM agent extracts atomic tasks (OpenAI if configured; fallback uses headings).
- The first task is dispatched to Dev automatically with a reminder to include `[task:N] done` upon completion.
- On Dev ‘done’, PM marks the current task done and dispatches the next. On error, PM auto‑retries up to `pm_max_retry`.
- Use the Tasks panel to filter, Mark Done/Retry/Failed, Reopen, Dispatch next, and Export CSV.
- View a compact dashboard at `/tasks` (auto‑refreshing).

Run Modes
- Simulated Apply (default): Patch bubbles stream; Apply button publishes patch/log/done — no filesystem writes.
- Real Apply (guarded): Set `APPLY_REAL=1` on the app and `ADAPTER_ALLOW_REAL_APPLY=1` on the adapter (and configure `CODEX_BIN`/`CODEX_API_KEY`). The app forwards `/ui/apply` to the adapter; the banner shows “Apply: Real”.
- Offline Fallbacks: Adapter supports `/open <path>` and `/apply <patch>` without CLI. Real CLI requires the envs above.

Providers
- Per-room provider selection: Echo (default) or OpenAI.
- Env defaults: `PROVIDER=openai` and `OPENAI_API_KEY` for global default; or choose in the UI per room.

PM ↔ Dev
- Only the PM room exists on first launch; use the “+” button in the Agents list to create your DEV agent (pick the repo path you want it to work in).
- In the PM pane, click “Send to Dev” or type `/to-dev …` to forward a message to the Dev room. Optionally set `PM_AGENT_MODE=openai` to rewrite PM text into a developer instruction.
- In the Files sidebar, right-click any file and use “Send to PM/DEV” to attach the snippet to whichever pane is active. Attachments show up as chips next to the composer, can be stacked, and the file contents ride along with your next message without bloating chat history.
 - Strict ack: Dev should include `[task:N] done` when a step is complete (the PM reminder is sent with each dispatch).

Security
- Optional basic auth via `BASIC_AUTH_USER/PASS`. A simple login form sets a session cookie.
- Rate limits (`RATE_LIMIT_PER_MIN`) and CORS (`CORS_ALLOW_ORIGINS`).

Testing
- make test — runs pytest (API + UI routes) and skips long-lived SSE tests.
- make hooks — runs black/ruff/whitespace hooks.

Contributing
- See `CONTRIBUTING.md` for workflow, coding style, and PR/commit guidelines.
- See `AGENTS.md` for repository conventions used by agent contributors.

Configuration
- See `config/.env.example` for all env vars (server + adapter) and recommended defaults.
 - Useful: `PM_MAX_RETRY` (or Admin form), `WEBHOOK_URL` (receives task_failed and summary events).

Folder Map
- `server/` Starlette app, providers, SSE broker, security, DB.
- `codex-adapter/` Node CLI sidecar with SSE proxy and safety checks.
- `web/` HTMX templates + static CSS/JS.
- `tests/` pytest (httpx-based) with broker-level assertions.
- `infra/` docker-compose.
 - `config/` env examples and MCP configs.

Operations
- Enable Real Apply safely:
  - App: `APPLY_REAL=1`; Adapter: `ADAPTER_ALLOW_REAL_APPLY=1`, set `CODEX_BIN`/`CODEX_API_KEY`.
  - Restrict commands with `ADAPTER_ALLOW_COMMANDS` and/or `ADAPTER_DENY_COMMANDS` (verbs like `/open`, `/apply`).
  - Adapter enforces `REPO_ROOT` as the only working directory.
- Health:
  - Adapter badge uses a fast `GET /codex/version` probe; see header chips.
  - App health: `GET /health`.
- Auth:
  - Set `BASIC_AUTH_USER`/`BASIC_AUTH_PASS` and use `/login` for a cookie session.
