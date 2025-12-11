# Core Dev/PM Chat (Starlette + HTMX + Codex Adapter)

A minimal, streaming chat UI with two panes (PM and Dev), a file browser, and a Codex CLI sidecar. The app uses Starlette + HTMX; events stream over SSE. Room history is stored in SQLite and rendered on load with infinite-back scroll.

Quickstart
- Local (simulation mode):
  - make setup
  - Ensure approvals/network/sandbox defaults allow installs: export
    `CODEX_APPROVAL_POLICY=on-request`, `CODEX_SANDBOX_MODE=danger-full-access`,
    and `CODEX_NETWORK_ACCESS=1` (these are already set in `.env`; avoid `never`).
  - In separate shells: `make dev-backend`, `python tools/codex_local_adapter.py`,
    and `make mcp-task-registry-supervise` (keeps MCP up for PM/DEV tools).
  - Open http://localhost:8800
- Optional separate processes:
  - make dev-backend (backend only on :8800)
  - make dev-codex (adapter only on :8787)
- make smoke-codex (optional) — once services are running, fire a single prompt through the adapter to verify CLI auth/stdin still works
- make kill (cleanup lingering dev services if a port is stuck)
- Docker Compose (app + adapter):
  - make compose-up

Run Spec Agent Fixture
- This repo also carries the "Run Spec agent fixture" for integration smoke checks.
- Launch the app with `make dev` (backend :8800, adapter :8787) and verify the
  scaffold files it expects.

Make Targets
- make setup — create venv, install deps, install git hooks
- make dev — run backend (reload) and codex-adapter concurrently (ports :8800 and :8787)
- make dev-backend — backend only (binds BACKEND_HOST, default 0.0.0.0) on :8800
- make dev-codex — Node adapter only on :8787
- make mcp-task-registry — start the MCP stdio server for PM/DEV tools (reads
  TASK_REGISTRY_API_BASE, defaults to http://localhost:8800)
- make mcp-task-registry-health — one-shot health probe for the MCP server
- make mcp-task-registry-supervise — keep the MCP server running with restart/backoff
- Local Codex adapter (Python, temporary):
  - The `codex-ada-local` make target is temporarily disabled because
    sourcing `.env` can set `CODEX_DEFAULT_MODEL`/`CODEX_FLAGS` in a way
    that requires HTTP auth and may yield `401 Unauthorized` during smoke
    tests. Run it directly instead:
    - `python tools/codex_local_adapter.py`
    - Optionally clear env overrides when using make: `CODEX_FLAGS= CODEX_DEFAULT_MODEL= make -e codex-ada-local-direct`
- make kill — stop lingering uvicorn/node dev processes (uses BACKEND_PORT)
- make test — run pytest with coverage
- make fmt — format Python via Black
- make lint — run Ruff checks
- make smoke-codex — exercise the adapter via `tools/codex_adapter_bench.py` (fails fast if CLI auth/env vars are misconfigured)
- make hooks — run pre-commit across repo
- make compose-up / make compose-down — Docker compose
- tools/run_precommit.sh — convenience wrapper that sets PRE_COMMIT_HOME inside the repo before running all hooks (useful on hosts where ~/.cache is read-only).
- make reset-db — delete `var/data.db` and any stored transcripts; restarts will re-create the default PM agent

PM Orchestrator (Markdown → Tasks → Dev)
- In the PM pane, click “Run Spec” to upload a `.md` file. The PM agent extracts atomic tasks (OpenAI if configured; fallback uses headings). New: multi-agent Run Specs support blocks like `# DEV0: FastAPI` / `---` / `# TEST1: Node` with a final `# INTEG TEST` block; tasks route to the matching DEV label and stream back into PM.
- The first task is dispatched to Dev automatically with a reminder to use the structured tool `dev_task_update` (POST `/api/task_registry/dev_task_update`) so the registry reflects every heartbeat and completion.
- On Dev ‘done’, PM marks the current task done and dispatches the next. On error, PM auto‑retries up to `pm_max_retry`.
- Use the Tasks panel to filter, Mark Done/Retry/Failed, Reopen, Dispatch next, and Export CSV.
- View a compact dashboard at `/tasks` (auto‑refreshing).

Structured Task Registry
- `/tasks` now includes a “Structured Task Timeline” card backed by `server/task_registry.py`. It shows each `task:ID`, assignee, and the last few `dev_task_update` calls so PMs can see blocked/ready-for-review states without parsing prose.
- PM/DEV MCP tools map directly to HTTP endpoints:
  - `POST /api/task_registry/pm_assign_task` — payload `{task_id, dev_agent_id, instructions, summary}` seeds/updates a task and moves it to `in_progress`.
  - `POST /api/task_registry/dev_task_update` — payload `{task_id, status, summary, details?, evidence?}` records heartbeat/blocked/ready-for-review updates.
- `POST /api/task_registry/pm_confirm_task` — payload `{task_id, decision: accepted|changes_requested, notes?}` finalizes review.
- `POST /api/task_registry/copy_from_dev` — payload `{dev_room, source_path, dest_path, overwrite?}` copies files/dirs from a DEV workspace into the PM workspace (exposed via the `pm.copy_from_dev` MCP tool) so integration tasks can stage assets without hand-written rsync commands.
- The MCP server wrapper at `tools/task_registry_mcp_server.py` exposes those endpoints as real MCP tools so Codex can invoke them natively. Launch Codex with the golden inline config (no config.toml) as follows:
- Use the GOLDEN inline Codex launch (no config.toml) to enable MCP:
  - The MCP stdio server is now async/non-blocking with per-call timeouts and a
    shared SSE subscriber. Tune concurrency with
    `TASK_REGISTRY_MCP_MAX_CONCURRENCY` (default 8) and per-call timeout with
    `TASK_REGISTRY_MCP_CALL_TIMEOUT` (default 25s, always under the rmcp 60s cap).
  - The task/state SQLite DB will auto-fall back to a writable temp location
    (`/tmp/core-dev-pm-chat-htmx/data.db` by default) if `DB_PATH` points to a
    read-only path in PM sandboxes. You can pin it explicitly via `DB_PATH`.
  - The server will fall back from SSE to polling quickly; prefer shorter waits
    (e.g., 20–30s) in loops instead of single long waits to avoid timeouts.

  ```
  RUST_LOG=rmcp=trace,codex_rmcp_client=trace,codex_core::mcp_connection_manager=trace \
  CODEX_HOME=/home/m4xx3d0ut/.codex \
  codex exec --sandbox danger-full-access \
    -c 'model="gpt-5-codex"' \
    -c 'model_reasoning_effort="medium"' \
    -c 'projects."/home/m4xx3d0ut/git/core-dev-pm-chat-htmx".trust_level="trusted"' \
    -c 'projects."/home/m4xx3d0ut/git/core-dev-pm-chat-htmx".network_access=true' \
    -c 'mcp_servers.task_registry.command="/home/m4xx3d0ut/git/core-dev-pm-chat-htmx/.venv/bin/python3"' \
    -c 'mcp_servers.task_registry.args=["/home/m4xx3d0ut/git/core-dev-pm-chat-htmx/tools/task_registry_mcp_server.py"]' \
    -c 'mcp_servers.task_registry.cwd="/home/m4xx3d0ut/git/core-dev-pm-chat-htmx"' \
    -c 'mcp_servers.task_registry.startup_timeout_sec=30' \
    -c 'mcp_servers.task_registry.env.TASK_REGISTRY_API_BASE="http://localhost:8800"' \
    -c 'mcp_servers.task_registry.env.TASK_REGISTRY_MCP_DEBUG="1"' \
    -c 'mcp_servers.task_registry.env.TASK_REGISTRY_MCP_RAW="1"' \
    -c 'mcp_servers.task_registry.env.TASK_REGISTRY_MCP_LOG="/home/m4xx3d0ut/git/core-dev-pm-chat-htmx/var/logs/task_registry_mcp.log"' \
    "test prompt, brief reply please"
  ```

  This replaces the old `config.toml` seeding; all Codex launches (adapter/DEV/PM) must follow this inline format so MCP tools and device auth work reliably.
- MCP debug logging now defaults on and writes to `var/logs/task_registry_mcp.log`
  (override with `TASK_REGISTRY_MCP_LOG`, disable with `TASK_REGISTRY_MCP_DEBUG=0`).
- Verify the wiring via `codex mcp list` (should show `task_registry`) and `codex mcp get task_registry`. Once the MCP server is enabled, the PM/DEV prompts will mention `pm_assign_task`, `dev_task_update`, and `pm_confirm_task` as first-class tools and Codex will call them directly instead of attempting HTTP requests inside the agent context.
- In any PM/DEV pane you can run `/mcp list` to execute `codex mcp list` from the backend and stream the current server list into the timeline for quick confirmation.
- `GET /api/task_registry/tasks?states=ready_for_review&history=5` returns JSON for automation; the HTMX panel polls `/ui/task_registry` every ~12s and exposes filters for state + history depth.
- CLI helpers:
  - `make task-log TASKARGS="--state in_progress --history 5"` prints a textual snapshot.
  - `make smoke-tasks` runs a deterministic assign → blocked → ready_for_review → accepted flow against the SQLite registry.

Run Modes
- Simulated Apply (default): Patch bubbles stream; Apply button publishes patch/log/done — no filesystem writes.
- Real Apply (guarded): Set `APPLY_REAL=1` on the app and `ADAPTER_ALLOW_REAL_APPLY=1` on the adapter (and configure `CODEX_BIN`/`CODEX_API_KEY`). The app forwards `/ui/apply` to the adapter; the banner shows “Apply: Real”.
- Offline Fallbacks: Adapter supports `/open <path>` and `/apply <patch>` without CLI. Real CLI requires the envs above.

Providers
- Per-room provider selection: Codex (default), Echo, or OpenAI. When a room is set to Codex, regular text is wrapped in `/chat …` and slash commands run verbatim via the adapter using the agent's workspace.
- Env defaults: `PROVIDER=codex` out of the box; set `PROVIDER=openai` (and `OPENAI_API_KEY`) or `PROVIDER=echo` to change the global default, or just choose per room in the UI.
- Codex-specific helpers: use `/model <name>` to pin a Codex model (e.g., `gpt-5-codex`, `gpt-4.1-mini`), `/approvals <mode>` to toggle approval policy, `/sandbox <mode>` and `/network <on|off>` to adjust sandbox + network permissions, and `/status` for the current settings summary.

Codex PM Orchestration
- To run PM planning (task extraction and summaries) via Codex instead of the Chat API:
  - export `FEATURE_CODEX_PM=1`
  - ensure the PM pane’s Provider is set to `Codex` (or export `PROVIDER=codex`)
  - run `make dev` (or `make dev-backend` plus `make dev-codex`)
  - upload a Markdown spec via “Run Spec”; PM extraction and summary will use Codex. If Codex is unavailable, the app falls back to the existing OpenAI/fallback paths.

PM ↔ Dev
- Only the PM room exists on first launch; use the “+” button in the Agents list to create your DEV agent (pick the repo path you want it to work in).
 - Right‑click an agent in the list to Export (JSON transcript), Archive (hide from list), or Delete (remove the agent and all its messages/tasks). PM cannot be archived/deleted.
- In the PM pane, type `/to-dev …` to forward a message to the Dev room, or just address the DEV agent directly from its pane. Optionally set `PM_AGENT_MODE=openai` to rewrite PM text into a developer instruction.
- Multi-line PM fanout: send one message with lines like `DEV1: /status` and `TEST1: /status`; each line routes to the matching agent and streams back into PM with the label prefix.
- In the Files sidebar, right-click any file and use “Send to PM/DEV” to attach the snippet to whichever pane is active. Attachments show up as chips next to the composer, can be stacked, and the file contents ride along with your next message without bloating chat history.
- Structured ack: Dev must POST `/api/task_registry/dev_task_update` with status `ready_for_review` (and summary/evidence) when a task is complete; `[task:N] done` is still parsed as a compatibility fallback.

PM Workspaces
- Every PM agent gets a dedicated git-initialized workspace under `PM_WORKDIRS` (defaults to `local_pm_workdirs/`). The default PM lives in `local_pm_workdirs/default`; new rooms receive `<room>-<timestamp>` folders so the Codex CLI always runs from their sandbox.
- `make reset-db` also prunes these directories unless `PM_WORKDIRS_PRUNE_ON_RESET=0`. Keep them around for audit trails by setting that env var to zero.
- Codex commands always execute from the agent's workspace (PM) or the DEV path chosen when adding the agent, so slash commands are scoped safely.

Files / Repos
- `config/repos.json` is the source of truth for the Files dropdown. Entries look like `{ "label": "my-repo", "path": "/home/you/git/my-repo" }`.
- `FILES_PROJECTS_ROOT` points to your top-level git folder (e.g., `/home/m4xx3d0ut/git`). This expands allowed paths and is where new projects are created when you add a DEV agent using a bare name.
- Discovery is opt-in: set `FILES_DISCOVER_ALL_PROJECTS=1` to list every immediate subfolder under `FILES_PROJECTS_ROOT` that has a `.git` directory. When `0` (default), only repos explicitly in `config/repos.json` (plus any new ones the app adds when you create them) appear in the Files select.
- The app persists newly created projects into `config/repos.json` so they show up in the Files select without enabling global discovery.
- Add Agent tip (DEV): in the modal, you can type a bare project name (no slashes) in Path to create a new repo under `FILES_PROJECTS_ROOT`. A small hint appears under the field when Kind = DEV. The new repo is git-initialized, mounted into the PM workspace, and written to `config/repos.json` automatically.

DB Seeding (optional)
- By default, the app creates only the `pm` room. It does not create a DEV agent for each repo.
- If you explicitly set `SEED_DEV_AGENTS_FROM_REPOS=1`, the app will create DEV agents only for the repos listed in `config/repos.json` (not for auto-discovered ones). This keeps seeding deterministic and opt-in.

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
- Codex Adapter & Auth:
  - Prefer letting the adapter reuse `~/.codex/auth.json` (run `codex auth login` or press the in‑app **Codex Auth** button). Only set `OPENAI_API_KEY`/`OPENAI_ORG_ID` in the environment if you intentionally want to override the CLI token; stray exports will cause the SDK to pick up the wrong org/key and every call will fail.
  - Run `make smoke-codex` anytime you tweak auth or env vars; it streams a quick `status` prompt through `/codex/message/stream` and surfaces credential errors immediately.
  - To change sandbox behavior per request, send `sandboxMode`, `approvalPolicy`, or `networkAccessEnabled` via the FastAPI provider UI. The adapter enforces `REPO_ROOT` so workspaces cannot escape the repo unless explicitly whitelisted.
- Enable Real Apply safely:
  - App: `APPLY_REAL=1`; Adapter: `ADAPTER_ALLOW_REAL_APPLY=1`, set `CODEX_BIN`/`CODEX_API_KEY`.
  - Restrict commands with `ADAPTER_ALLOW_COMMANDS` and/or `ADAPTER_DENY_COMMANDS` (verbs like `/open`, `/apply`). The app-generated `/chat ...` helper is always permitted so Codex provider responses work out of the box.
  - Local dev shortcut: set `ADAPTER_ALLOW_ALL=1` to bypass the allow/deny lists entirely so you can exercise every slash command without editing the allowlist.
  - Adapter enforces `REPO_ROOT` (plus any paths listed in `CODEX_ALLOWED_ROOTS`) as the only working directories.
- Health:
  - Adapter badge uses a fast `GET /codex/version` probe; see header chips.
- App health: `GET /health`.

Ports & LAN Access
- Backend: `:8800` (configurable with `BACKEND_PORT`).
- Adapter: `:8787` (configurable via `PORT`/`CODEX_PORT`/`CODEX_ADAPTER_PORT`).
- Local LAN: dev targets bind to `0.0.0.0` by default. Reach the app at `http://<your-host-ip>:8800`. Override with `BACKEND_HOST=127.0.0.1` to restrict to localhost.
- Auth:
  - Set `BASIC_AUTH_USER`/`BASIC_AUTH_PASS` and use `/login` for a cookie session.
- PM workspaces & reset:
  - `PM_WORKDIRS` defines the PM sandbox root; `PM_WORKDIRS_PRUNE_ON_RESET=0` preserves workdirs when running `make reset-db`.
- Codex adapter tuning:
  - `REPO_ROOT` must be the absolute project root so PM workspaces and DEV paths stay inside the allowed sandbox; `make dev` exports it automatically, but set it manually if you run `npm run dev` yourself.
  - `CODEX_FLAGS` (default `--search --full-auto`) prepends CLI flags, `CODEX_ALLOWED_ROOTS` whitelists extra repos, and `CODEX_TOKEN_PATH` lets the adapter pick up a host token automatically.
  - The adapter also reads `~/.codex/auth.json` (override via `CODEX_AUTH_JSON`) and injects any stored API/access tokens into `CODEX_API_KEY`/`CODEX_AUTH_TOKEN`, so a normal `codex auth login` session is enough for CLI calls.
  - When a pane’s provider is set to Codex you’ll see a **Codex Auth** button; it runs `codex auth login` on the host and streams the flow back into that pane so you can copy the magic link/code without leaving the UI.
  - Headless Codex login: set `BROWSER=/bin/true` (or another no-op command) on the host so `codex auth login` only streams the magic link to the pane without spawning a local browser window.
  - Want to poke at `codex proto` directly? Run `node tools/codex_proto.js` (after sourcing `.env`) and interact with the raw JSONL stream; type `/quit` to exit.
  - Production hardening (systemd units, adapter binding, reverse proxy) lives in `infra/DEPLOYMENT.md`.
- Codex-local exec flag coverage (maps to `codex exec`):
  - Always adds `exec --json`; resumes with `resume <threadId> <msg>` when a room-scoped thread
    id exists.
  - `-m/--model` via `/model <name>`; `-a/--approvals` via `/approvals <mode>`; `-s/--sandbox`
    via `/sandbox <mode>`.
  - `-p/--profile` via `/profile <name>`; `--include-plan-tool` via `/plan on|off` (defaults to
    on for PM→DEV handoffs and Run Spec extraction when using codex-local).
  - `--full-auto` via `/full-auto on|off`; guarded `--dangerously-bypass-approvals-and-sandbox`
    via `/danger on` then `/danger confirm` (room-scoped, shown in `/status`).
  - Repeated `-c key=value` via `/config k=v ...` (stored JSON list, shown as a count in
    `/status`).
  - Image arguments `-i FILE` are attached automatically when the UI sends image uploads in the
    message context; paths are clamped to `REPO_ROOT`. A `/image` helper command is planned but
    not wired yet.
  - The adapter injects `--skip-git-repo-check` when the target workspace lacks `.git/` (unless
    already present in `CODEX_FLAGS`).
  - Any extra flags can be forced with `CODEX_FLAGS` or by editing `CODEX_BIN`/`CODEX_FLAGS` in the
    adapter env; options like `--output-schema`, `--color`, or `--output-last-message` are not
    surfaced as slash commands today.
- Codex MCP/Agents SDK (experimental): set `FEATURE_CODEX_MCP=1` and configure the `CODEX_MCP_*` env vars if you want the backend to launch `codex mcp` as an MCP server and stream via the OpenAI Agents SDK instead of the legacy Node adapter. Sandbox/edit/network permissions are injected via a generated Codex config (base64 TOML), so you don’t have to guess CLI flags; see `config/.env.example` for knobs that match the [Edit + Network permissions](https://developers.openai.com/codex/sdk/?utm_source=openai#sandbox) guidance. When running this mode we read the host’s `~/.codex/auth.json` (or `CODEX_AUTH_JSON`) to hydrate `OPENAI_API_KEY`, so the same `codex auth login` session powers both the CLI and the SDK without copying keys around.
  - Important: the stored `access_token` that `codex auth login` creates is **not** enough for the Agents SDK. Run `codex auth login --api-key sk-...` (or set `OPENAI_API_KEY`) once so the key is written to `auth.json`; afterward the backend will pick it up automatically.
