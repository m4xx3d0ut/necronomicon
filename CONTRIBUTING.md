# Contributing

Thanks for helping improve Core Dev/PM Chat. This guide summarizes how we work in this repo.

## Development
- Use `make setup` once, then `make dev` (app on `:8000`) and `make dev-codex` (adapter on `:8787`).
- Useful targets: `make test`, `make fmt`, `make lint`, `make hooks`, `make compose-up`.
- Primary docs live in `README.md`, architecture and roadmap in `FEAT.md`, and contributor rules in `AGENTS.md`.

## Code Style
- Python: Black (line length 88), 4 spaces; Ruff for lint.
- TypeScript/JS: Prettier + ESLint (recommended rules), 2 spaces.
- Naming: snake_case (Python), kebab-case (web file names), PascalCase (classes/components).
- HTMX: keep `hx-*` attributes near the trigger; partials in `web/templates/partials/` named `_{feature}.html`.

## Testing
- Back end: `pytest` with tests under `tests/` (mirrors source tree).
- Aim for 70%+ coverage on changed lines; include SSE/HTMX interactions where feasible.
- Run `make test` locally; long‑running SSE one‑shots may be skipped — broker‑level tests cover behavior.

## Commits & PRs
- Use Conventional Commits: `feat:`, `fix:`, `docs:`, `chore:`, `refactor:`, etc.
- Keep diffs focused and update docs/examples when behavior changes.
- PRs include: brief purpose, linked issues, screenshots or CLI logs, and test notes.

## Security & Config
- Never commit secrets. Use `.env` (see `config/.env.example`).
- Typical vars: `OPENAI_API_KEY`, `GOOGLE_API_KEY`, `VLLM_BASE_URL`, `SSE_ALLOWED_ORIGINS`.
- MCP JSON lives in `config/mcp/` (no secrets).
- Validate CORS/SSE headers; sanitize user inputs (prompts, file paths).

## Project Structure
- `server/` – API (Starlette), SSE broker, providers, security, DB.
- `web/` – HTMX templates/partials and static assets.
- `agents/` – Dev/PM logic and transcripts.
- `tests/` – mirrors source; API and UI tests.
- `config/` – `.env.example`, MCP configs, settings.
- `infra/` – Docker/compose.

## Release Notes
- Maintain `CHANGELOG.md` (Keep a Changelog). Tag versions when releasing.

