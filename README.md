# Core Dev/PM Chat (Starlette + HTMX + Codex Adapter)

A minimal, streaming chat UI with two panes (PM and Dev), a file browser, and a Codex CLI sidecar. The app uses Starlette + HTMX; events stream over SSE. Room history is stored in SQLite and rendered on load with infinite-back scroll.

Quickstart
- Local (simulation mode):
  - make setup
  - make dev (app on :8000)
  - make dev-codex (adapter on :8787)
  - Open http://localhost:8000
- Docker Compose (app + adapter):
  - make compose-up

Run Modes
- Simulated Apply (default): Patch bubbles stream; Apply button publishes patch/log/done — no filesystem writes.
- Real Apply (guarded): Set `APPLY_REAL=1` on the app and `ADAPTER_ALLOW_REAL_APPLY=1` on the adapter (and configure `CODEX_BIN`/`CODEX_API_KEY`). The app forwards `/ui/apply` to the adapter; the banner shows “Apply: Real”.
- Offline Fallbacks: Adapter supports `/open <path>` and `/apply <patch>` without CLI. Real CLI requires the envs above.

Providers
- Per-room provider selection: Echo (default) or OpenAI.
- Env defaults: `PROVIDER=openai` and `OPENAI_API_KEY` for global default; or choose in the UI per room.

PM ↔ Dev
- In the PM pane, click “Send to Dev” or type `/to-dev …` to forward a message to the Dev room. Optionally set `PM_AGENT_MODE=openai` to rewrite PM text into a developer instruction.

Security
- Optional basic auth via `BASIC_AUTH_USER/PASS`. A simple login form sets a session cookie.
- Rate limits (`RATE_LIMIT_PER_MIN`) and CORS (`CORS_ALLOW_ORIGINS`).

Testing
- make test — runs pytest (API + UI routes) and skips long-lived SSE tests.
- make hooks — runs black/ruff/whitespace hooks.

Configuration
- See `config/.env.example` for all env vars (server + adapter) and recommended defaults.

Folder Map
- `server/` Starlette app, providers, SSE broker, security, DB.
- `codex-adapter/` Node CLI sidecar with SSE proxy and safety checks.
- `web/` HTMX templates + static CSS/JS; mockups under `/ui/mockups`.
- `tests/` pytest (httpx-based) with broker-level assertions.
- `infra/` docker-compose.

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
