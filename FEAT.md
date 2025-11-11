# FEAT: HTMX SSE Chat — PM/Dev Agents

## Goal & Non‑Goals
- Goal: Ship a usable HTMX chat UI with server‑sent events (SSE) that talks to LLM providers and supports two roles (Dev and PM) with room history and basic project ops.
- Non‑Goals (v1): Fine‑grained RBAC, multi‑tenant billing, complex prompt orchestration.

## Architecture (Most Viable Path)
- Web: HTMX + Tailwind (server templates) with responsive layout; desktop shows side‑by‑side PM/Dev panes plus a left project/dir browser.
- Backend (primary): Python Starlette (ASGI) on Uvicorn; native SSE via `StreamingResponse` or `sse-starlette`.
- Codex integration: Node “codex-adapter” service using the Codex npm package/CLI; Python calls it over HTTP and re-streams events to clients.
- Other providers: Python adapters for OpenAI (chat), Gemini, and VLLM (OpenAI-compatible HTTP) behind a single `Provider` interface.
- Agents: PM agent server-side; Dev agent bridged to Codex adapter (run commands, apply patches). Optional MCP connections (per-agent and shared).
- Storage: File-backed transcripts (JSONL) per room; simple in-memory KV for sessions in dev.

## Milestones & Acceptance Criteria
1) Repo Bootstrap
- Starlette skeleton (`/health`, `/events/:room`, static/templating), Tailwind build, Makefile. AC: `make dev` runs Starlette + web; `/health` returns 200.

2) Chat MVP (OpenAI chat only, Python)
- Endpoints: `POST /chat/:room` (send), `GET /events/:room` (SSE stream), basic prompt context + file snippet injection. AC: Token streaming and persisted history.

3) Dual Agents + Rooms
- Separate PM and Dev rooms; header tabs; transcript view; system prompts per agent. AC: Switching tabs resumes history/stream.

4) Provider Abstraction (Python)
- Implement `Provider` with `openai`, `gemini`, `vllm` adapters via `.env`. AC: Switching provider via env works without code change.

5) Dir Browser + Spec Upload
- Left pane repo tree; upload `.md` to agent; attach file snippets into context. AC: Selecting a file injects quoted snippet to prompt.

6) Codex Adapter Integration (Node sidecar)
- Node `codex-adapter/` exposing `POST /codex/tasks` and `GET /codex/events/:id` (SSE). Python forwards requests and re-streams. AC: Run `/open` and `/apply` against repo and see patch + transcript.

7) MCP Connections (optional for v1.1)
- Configs in `config/mcp/`; connect from UI per-agent. AC: One MCP tool call per agent works.

8) Security & Polish
- CORS/SSE hardening; rate limits; mobile layout; error toasts. AC: Basic auth gate; responsive checks pass.

## Project Structure
- `server/` Starlette app, providers, SSE, agents
- `codex-adapter/` Node service (Codex npm package + SSE proxy)
- `web/` templates, partials, HTMX snippets, static
- `agents/` prompts, bridges, transcripts
- `tests/` server + web tests (pytest + httpx)
- `config/` env, MCP configs
- `infra/` Docker/compose

## Commands
- `make dev` run Starlette (uvicorn) + Tailwind watcher; optional `make dev-codex` to run Node adapter (nodemon)
- `make test` run `pytest` (API + SSE tests)
- `make fmt` run Black + Ruff + Prettier for web
- `make build` build production images/bundles

## Risks & Mitigations
- SSE bridging (Node→Python): use heartbeat/ping and `Last-Event-ID`; Python re-streams to clients.
- Codex adapter availability: supervise process; retry with exponential backoff.
- Provider variance: normalize error types and stream shapes in Python `Provider`.

## Open Questions
- Exact Codex SDK vs CLI surface for patch streaming?
- Where to persist transcripts in prod (SQLite vs S3)?
- Auth scope for MVP (single password vs none for internal)?

## Definition of Done (v1)
- Milestones 1–6 complete; pytest covers providers and SSE; responsive UI; documented env (`OPENAI_API_KEY`, `GOOGLE_API_KEY`, `VLLM_BASE_URL`).
