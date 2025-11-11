# Codex Adapter (Node)

Purpose
- Bridge Python Starlette to the Codex npm package/CLI.
- Exposes minimal HTTP surface used by the Python app.

Endpoints (stubbed)
- `GET /health` – readiness probe.
- `POST /codex/tasks` – start a task; responds with `{ id }`.
- `GET /codex/events/:id` – SSE stream of task logs/events (stubbed stream).

Notes
- Replace stubs with actual Codex SDK/CLI integration.
- Keep this service stateless; Python handles persistence.
