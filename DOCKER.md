# Docker & Postgres Plan

Context
- Run Spec runs have shown DB state drift and flaky tables under SQLite (tmp fallbacks,
  concurrent writes). Goal: move both stores to PostgreSQL and run the dev stack under
  Docker Compose for reproducible testing.

Migration to PostgreSQL
- Target Postgres 16 with one instance and two schemas: `app` (chat/events/tasks) and
  `task_registry` (structured tasks). Keep one database for now to simplify ops.
- New env vars (fall back to existing `DB_PATH` / `TASK_REGISTRY_DB_PATH` only during
  transition):
  - `APP_DATABASE_URL=postgresql+psycopg://coredev:coredev@postgres:5432/app`
  - `TASK_REGISTRY_DATABASE_URL=postgresql+psycopg://coredev:coredev@postgres:5432/app`
- Dependencies and code work:
  - Add `psycopg[binary]` and `sqlalchemy` (Core) to deps; centralize a pooled engine
    helper in `server/db.py`.
  - Replace sqlite calls with SQLAlchemy Core or parametrized psycopg; use
    `RETURNING id` instead of `last_insert_rowid()`.
  - Mirror changes in `server/task_registry.py` with explicit transactions and row locks
    where state transitions must stay monotonic.
  - Add Alembic with two heads (app, task_registry); initial migration should recreate
    the current tables now defined imperatively.
- Data migration:
  - Script `tools/migrate_sqlite_to_pg.py` reads `var/data.db` and `var/task_registry.db`
    and bulk-inserts into Postgres (COPY or batched inserts).
  - Include dry-run and checksum summaries so counts match before flipping envs.
- Testing:
  - Fixture to provision a clean Postgres per test run (`TEST_DATABASE_URL` pointing at
    the compose postgres); apply Alembic before collection.
  - Update sqlite-specific assertions (temp fallback, `last_insert_rowid`) to use
    factories that work on both engines.
  - Add smoke tests for migration and for concurrent task updates to prevent regressions.
- Ops/rollout:
  - Update `.env.example` and README quickstart to prefer Postgres; mark sqlite as
    deprecated.
  - Add `make db-upgrade` (Alembic upgrade head) and `make migrate-from-sqlite` wrappers.
  - Brownout plan: copy `var/*.db`, run migrator, flip envs, restart stack; rollback =
    restore sqlite paths and envs.

Docker Compose for dev/test
- Add `infra/docker-compose.dev.yml` (leave existing `infra/docker-compose.yml` intact).
- Services:
  - `postgres`: `postgres:16-alpine`, volume `pgdata`, healthcheck `pg_isready`, init
    script creates db `app` and user `coredev/coredev` (healthcheck uses `-d app`).
  - `dev-backend`: python:3.13-slim; mounts repo; installs deps; command
    `uvicorn server.app:app --host 0.0.0.0 --port 8800`; env uses `APP_DATABASE_URL`,
    `TASK_REGISTRY_DATABASE_URL`, `CODEX_ADAPTER_URL=http://codex-local:8790`.
  - `codex-local`: python:3.13-slim; mounts repo and optional host `~/.codex`; installs
    the codex CLI (documented below) and runs `python tools/codex_local_adapter.py`;
    exposes 8790.
  - `task-registry-mcp`: python:3.13-slim; mounts repo; runs
    `python tools/task_registry_mcp_supervisor.py`; env points to backend URL.
  - Optional `pgweb` (profile gated) for debugging on :8081.
- Shared volumes:
  - `pgdata` for Postgres, `codex_home` bind to host `~/.codex` for CLI auth, `pm_workdirs`
    bind to `./local_pm_workdirs` to persist PM workspaces.
  - Host `var/` is bind-mounted for logs/session artifacts.
  - Host REPO_ROOT `/home/m4xx3d0ut/git` is bind-mounted so PM/DEV agents can copy files
    across sibling repos during Run Spec tasks.
- Env file template (`config/.env.docker.example`):
  - `APP_DATABASE_URL=postgresql+psycopg://coredev:coredev@postgres:5432/app`
  - `TASK_REGISTRY_DATABASE_URL=postgresql+psycopg://coredev:coredev@postgres:5432/app`
  - `CODEX_HOME=/workspace/.codex`
  - `CODEX_LOCAL_PORT=8790`
  - `CODEX_LOCAL_URL=http://codex-local:8790`
  - `CODEX_BIN_HOST=/home/m4xx3d0ut/git/core-dev-pm-chat-htmx/infra/codex-wrapper.sh` (required; bind-mounts into `/usr/local/bin/codex`)
  - `CODEX_PACKAGE_HOST=/home/m4xx3d0ut/.nvm/versions/node/v22.13.1/lib/node_modules/@openai/codex` (required; bind-mounts vendor assets)
  - `CODEX_VENDOR_HOST=/home/m4xx3d0ut/.nvm/versions/node/v22.13.1/lib/node_modules/@openai/codex/vendor` (required; supplies platform binary)
  - `CODEX_VENDOR_DIR=/usr/local/vendor` (container path used by codex.js)
  - `CODEX_HOME_HOST=/home/m4xx3d0ut/.codex` (mounted read/write so sessions/rollouts can be written)
  - `CODEX_BIN=/usr/local/bin/codex` (container path used by adapter)
  - `TASK_REGISTRY_API_BASE=http://dev-backend:8800`
  - `SSE_ALLOWED_ORIGINS=*` for local dev; tighten in CI/prod.
- Bring-up flow:
  - `docker compose -f infra/docker-compose.dev.yml --profile pgweb up --build` (omit
    profile if pgweb not needed).
  - `docker compose exec dev-backend alembic upgrade head` after first boot.
  - Ports are bound to `0.0.0.0` for LAN access; reach the UI at `http://<host-ip>:8800`.
  - `docker compose logs -f dev-backend task-registry-mcp` to watch health.
  - Smoke: `docker compose exec dev-backend make smoke-tasks` and
    `docker compose exec codex-local python tools/smoke_codex_local.py --mode mcp-health`.
  - Make targets: `make compose-dev-up` / `make compose-dev-down` wrap the dev file.
- Codex CLI inside containers:
  - Bake the CLI into the python base image (download the Linux binary) or bind-mount the
    host binary; bind-mount your host `~/.codex` via `CODEX_HOME_HOST` so device auth is
    reused by `codex-local` (`/workspace/.codex` in the container).

Run Spec agent smoke (tests/specs/run_spec_agent.md) under Docker
- Preconditions:
  - Codex CLI is authenticated on the host (`~/.codex`) and mounted via `CODEX_HOME_HOST`.
  - Postgres URLs set in `.env` or `config/.env.docker.example`; compose mounts
    `/home/m4xx3d0ut/git`, `local_pm_workdirs`, and `var` to keep FILES/PM paths aligned.
- Start stack:
  - `make compose-dev-up`
  - Watch health: `docker compose -f infra/docker-compose.dev.yml logs -f dev-backend task-registry-mcp`
- Smoke registry + adapter:
  - `docker compose -f infra/docker-compose.dev.yml exec dev-backend make smoke-tasks`
  - `docker compose -f infra/docker-compose.dev.yml exec codex-local python tools/smoke_codex_local.py --mode mcp-health --backend-url http://dev-backend:8800`
- Run the Run Spec agent fixture:
  - `docker compose -f infra/docker-compose.dev.yml exec dev-backend pytest tests/specs/run_spec_agent.md`
  - Add registry coverage: `docker compose -f infra/docker-compose.dev.yml exec dev-backend pytest tests/test_task_registry_mcp.py`
  - Optional live stream: `docker compose -f infra/docker-compose.dev.yml exec dev-backend python tools/pm_task_stream_listener.py --url http://dev-backend:8800/api/task_registry/stream`
- Tear down:
  - `make compose-dev-down` (append `-v` to drop Postgres data if you need a clean slate).

Sequenced work items
1) Land infra: add psycopg/sqlalchemy deps, Alembic scaffolding, and
   `infra/docker-compose.dev.yml` with postgres + services above.
2) Refactor `server/db.py` to SQLAlchemy/psycopg with optional sqlite fallback during
   migration.
3) Refactor `server/task_registry.py` to Postgres with transactional guards.
4) Build migration + smoke scripts; document rollback.
5) Update tests, Makefile targets, README, and `.env.example`.
6) Cut over dev/CI to Postgres; remove sqlite fallbacks once stable.

Acceptance checks for cutover
- `make test` passes against Postgres (no sqlite fixtures).
- `make smoke-tasks` and `smoke_codex_local.py --mode mcp-health` succeed under compose.
- Run Spec roundtrip shows task registry and chat history surviving container restarts
  (pgdata volume).
- sqlite paths no longer appear in logs; env defaults point at Postgres URLs.
