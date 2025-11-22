Test Coverage Plan

Overview
- Date: 2025-11-18 (local run via `make test`).
- Overall: 61% for server/* (pytest --cov=server).
- Largest gaps: `server/app.py` (51%), `server/codex_sdk.py` (26%),
  `server/codex_mcp.py` (52%), `server/fs.py` (70%), `server/db.py` (78%).
- Warnings: ResourceWarning for unclosed SQLite connections in
  `tests/server/test_repo_choices.py`; add a cleanup fixture to close the
  global DB connection after tests.

Targets
- Short term: reach ≥70% overall with hermetic unit tests (no network, no SSE).
- Module goals: app.py mid-60s, codex_sdk ≥45%, codex_mcp ≥75%, fs ≥80%,
  db ≥85% on admin/dev helpers.

Priorities (High → Medium)
- High: `server/app.py` slash commands, admin routes, context/timeline helpers.
- High: `server/codex_sdk.py` translation + API-key-absent start path.
- Medium: `server/codex_mcp.py` managed config + stdio params.
- Medium: `server/fs.py` safe paths, repo index TTL/limits, display helpers.
- Medium: `server/db.py` dev seeding/backfill, archive/unarchive/delete/export.
- Medium: `server/security.py` malformed cookie/basic auth edges.

Add Tests — Ready to Implement

1) tests/test_codex_local_commands.py
- POST `/chat/pm` slash commands via `httpx.ASGITransport(app=app)`;
  cover `/model`, `/approvals`, `/sandbox`, `/network`, `/status`, `/task`.
- Unit helpers: `_normalize_approval_value` (app.py:732), `_parse_optional_bool`
  (765), `_chunk_text` (568), `_read_limited_bytes` (575), `_filter_time_hm`
  (1717).

2) tests/test_agents_admin.py
- GET `/ui/agents?include_archived=1`; POST `/ui/agents/add`, `/archive`,
  `/unarchive`, `/delete`, `/export`, `/ui/pm/settings`.
- Monkeypatch `server.workspaces._ensure_git_repo`, `server.fs.add_repo_to_config`,
  `server.app._ensure_pm_repo_link` to avoid real git/FS writes.

3) tests/test_codex_sdk_translate.py
- Drive `_translate_raw_response` and `_translate_run_item` branches with stub
  objects; assert emitted dicts for output_text delta/done, completed, error,
  refusal, reasoning, tool start/end, mcp approvals.
- Cover `start_task` when `API_KEY_READY` is False and `aclose` cancellation.

4) tests/test_codex_mcp_params.py
- `build_managed_config_base64` scenarios: explicit env passthrough, sandbox
  modes, `CODEX_MCP_ALLOW_NETWORK`, edit perms.
- `_build_stdio_params` parses `CODEX_MCP_ARGS/FLAGS`, injects
  `CODEX_CONFIG_TOML_BASE64`, preserves `REPO_ROOT`.

5) tests/test_fs_edges.py
- `safe_path` accept/deny traversal; `display_repo_path` root vs nested.
- `get_repo_index` honors `FILE_INDEX_TTL_SECONDS`, `FILE_INDEX_MAX_FILES`, and
  skips `.git`/`node_modules`.
- `list_tree` hides dotfiles and enforces `max_entries`.

6) tests/test_db_admin.py
- `ensure_dev_agents_for_paths`, `ensure_dev_paths`,
  `archive_agent`/`unarchive_agent`/`delete_agent`,
  `list_agents(include_archived=True)`.
- Monkeypatch `link_repo_into_workspace` and `slugify_workspace_name` to keep FS
  clean.

7) tests/test_security_edges.py
- Malformed auth cookie and bad basic-auth creds return 401 without crashes.

Hygiene
- Add a `session_cleanup` fixture to close the module-level SQLite connection
  after tests to silence ResourceWarnings.
- Use per-test env setup with `monkeypatch` to avoid cross-test leakage.
- Prefer unit-level helpers for string/IO utilities to keep runtime fast.

Execution Order (batches)
- Batch A: suites 1–3 → expected +8–10 pts overall.
- Batch B: suites 4–6 → push to low/mid-70s.
- Batch C: suite 7 + any stragglers → stabilize and raise fail-under.

Commands
- Run all tests: `make test`
- Lint/format: `make lint` and `make fmt`
- Optional gate: `pytest --cov=server --cov-fail-under=70 --maxfail=1`
