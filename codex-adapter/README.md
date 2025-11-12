# Codex Adapter (Node)

Purpose
- Bridge Python Starlette to the Codex npm package/CLI.
- Exposes minimal HTTP surface used by the Python app.

Endpoints (stubbed)
- `GET /health` – readiness probe.
- `GET /codex/version` – check CLI availability.
- `POST /codex/tasks` – start a task; responds with `{ id }`.
- `GET /codex/events/:id` – SSE stream of task logs/events (stubbed stream).

Notes
- Replace stubs with actual Codex SDK/CLI integration.
- Keep this service stateless; Python handles persistence.

Configuration
- `REPO_ROOT`: Absolute repo path for commands (default: adapter cwd)
- `CODEX_BIN`: Path/name of the Codex CLI binary (default: `codex`)
- `CODEX_API_KEY`: API key exported for the Codex process

Quick checks
1) Verify CLI: `curl localhost:8787/codex/version`
2) Start a task: `curl -X POST localhost:8787/codex/tasks -H 'content-type: application/json' -d '{"command":"/open FEAT.md"}'`
3) Stream events: `curl -N localhost:8787/codex/events/<id-from-step-2>`
