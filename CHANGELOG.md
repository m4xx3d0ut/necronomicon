# Changelog

All notable changes to this project will be documented in this file.
This project adheres to Keep a Changelog and (roughly) Semantic Versioning.

## [Unreleased]
- Real “apply” via adapter behind env flag (APPLY_REAL)
- Provider adapters (OpenAI/Gemini/VLLM) + room-level selection
- MCP connections (per‑agent/shared)
- UI polish: syntax highlight, nicer timestamps, banners
- Structured task registry (SQLite) with `/api/task_registry/*` endpoints, HTMX panel, and CLI helpers (`make task-log`, `make smoke-tasks`).
- Task registry MCP server (`tools/task_registry_mcp_server.py`) plus config wiring so Codex can invoke `pm.assign_task`, `dev.task_update`, and `pm.confirm_task` as native MCP tools.
- PM/DEV prompts and orchestrator now use the structured task tools (`pm.assign_task`, `dev.task_update`, `pm.confirm_task`) with compatibility shims for legacy `[task:N] done` tokens.

### Removed
- `/ui/mockups` static route and header link; legacy mockup assets are no longer shipped in the repo.

## [0.1.0] – 2025-11-12
### Added
- Starlette backend with SSE broker and endpoints: `/health`, `/chat/{room}`, `/events/{room}`.
- HTMX UI (Material dark): dual panes (PM/Dev), token aggregation, patch bubbles with diff rendering.
- File browser (HTMX): lazy tree + snippet injection (OOB) to PM/Dev inputs.
- Codex adapter (Node): CLI integration (`/codex/version`, `/codex/tasks`, `/codex/events/:id`), CODEX_BIN/API key support.
- Adapter offline fallbacks: `/open <path>` streams file; `/apply <patch>` emits patch + summary.
- Event shaping (adapter): `token`, `patch`, `log`, `tool`, `error`, `done`.
- Grouped tool events in UI: start/end with elapsed time; collapsible logs.
- Safe UI Apply endpoint: `POST /ui/apply/{room}` simulates apply (no writes) and streams patch/log/done.
- Unified timeline (SQLite): messages + events with pagination and remaining count; “Load older” + “Clear history”.
- Security: Basic auth (env), per‑IP path rate limiting, CORS config.
- Dev tooling: Makefile, pre‑commit (black, ruff), docker‑compose (app + adapter), config/.env.example.
- AGENTS.md contributor guide.

### Changed
- FEAT.md fully updated with current architecture, endpoints, config, and milestones.

### Notes
- Some SSE one‑shot tests are skipped due to ASGITransport flakiness; broker‑level tests cover behavior.
- Timestamps now use timezone‑aware UTC (`datetime.now(UTC)`).

[Unreleased]: ./
[0.1.0]: ./
