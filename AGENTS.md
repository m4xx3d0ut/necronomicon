# Repository Guidelines

## Project Structure & Module Organization
- Root currently contains `CONCEPT.md`. Planned layout:
  - `server/` – backend (API, SSE), adapters for OpenAI/Gemini/VLLM, MCP bridges.
  - `web/` – HTMX UI, templates/partials, static assets.
  - `agents/` – Dev/PM agent logic, shared utilities, transcripts.
  - `tests/` – backend and web tests; mirrors source tree.
  - `config/` – `.env.example`, MCP connection configs, app settings.
  - `infra/` – Docker/compose, deployment scripts.

## Build, Test, and Development Commands

**NOTE:** Test will hand in sandbox with the current state of project, provide user with local test sequence when needed.  DO NOT run in sandbox for testing requiring network or SSE.

- Prefer a `Makefile` with these targets:
  - `make dev` – run backend (reload) and web dev server.
  - `make test` – run all tests (`pytest` and/or `vitest/jest`).
  - `make fmt` – format code (Black/Prettier) across repo.
  - `make lint` – static checks (Ruff/ESLint) across repo.
  - `make build` – production bundles/containers.
- If no Makefile yet:
  - Backend (Python example): `python -m uvicorn server.app:app --reload`.
  - Web (Node example): in `web/` run `npm ci && npm run dev`.

## Coding Style & Naming Conventions
- Python: 4 spaces, Black (line length 88), Ruff for lint.
- TypeScript/JS: 2 spaces, Prettier + ESLint (recommended rules).
- Names: snake_case (Python), kebab-case (web file names), PascalCase (classes/components).
- HTMX: prefer `id="{area}-pane"`, `hx-*` attrs close to the triggering element; partials in `web/templates/partials/` named `_{feature}.html`.
- Keep responses and patch summaries wrapped (aim for <100 chars per line) to avoid SSE/log truncation.
- Line wrapping: keep Python source lines ≤ 88 chars (Black/Ruff E501). Split long
  string literals or expressions rather than disabling the rule.

## Testing Guidelines
- Back end: `pytest` with `tests/server/` and `test_*.py` files.
- Web: `vitest`/`jest` with `*.test.ts` in `tests/web/`.
- Aim for 70%+ coverage on changed lines; include SSE/HTMX interaction tests where feasible.
- Run locally via `make test` (or the per-tool commands above).

## Commit & Pull Request Guidelines
- Follow Conventional Commits: `feat:`, `fix:`, `docs:`, `chore:`, `refactor:`, etc.
- PRs must include: purpose summary, linked issues, screenshots or CLI logs, and test notes.
- Keep diffs focused; update docs/examples when behavior changes.

## Security & Configuration Tips
- Use `.env` (never commit secrets). Typical vars: `OPENAI_API_KEY`, `GOOGLE_API_KEY`, `VLLM_BASE_URL`, `SSE_ALLOWED_ORIGINS`.
- Store MCP connection JSON in `config/mcp/`; avoid secrets in repo.
- Validate CORS/SSE headers; sanitize user-supplied prompts and file paths.

## Agent-Specific Instructions
- Keep patches small and reversible; only touch files in scope.
- Use `apply_patch`; reference paths explicitly in discussions.
- Prefer repository-wide utilities over ad‑hoc scripts; add missing Make targets when needed.
