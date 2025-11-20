# Feature Notes and Required Practices

## Golden Codex Exec Format (mandatory for PM/DEV agents)
- **Do not rely on `config.toml`**. Launch every `codex exec` process using the inline
  `-c` flags shown in `BUG.md` under “GOLDEN CODEX EXEC FORMAT FOR DEV / PM AGENTS”.
- Always include:
  - `model=gpt-5-codex`, `model_reasoning_effort=medium`
  - Project trust + network for the active repo:
    `projects."/home/m4xx3d0ut/git/core-dev-pm-chat-htmx".trust_level="trusted"`
    and `...network_access=true`
  - Sandbox: `--sandbox danger-full-access`
  - MCP task registry wiring entirely via `-c`:
    `mcp_servers.task_registry.command`, `args`, `cwd`,
    `startup_timeout_sec`, and env keys for `TASK_REGISTRY_API_BASE`,
    `TASK_REGISTRY_MCP_DEBUG`, `TASK_REGISTRY_MCP_RAW`,
    `TASK_REGISTRY_MCP_LOG`
- This pattern guarantees device auth + MCP tool availability; any code paths that
  seed or read `config.toml` must be considered legacy and removed/ignored.
  Prior examples in `server/app.py`, `config/codex_pm_config.toml`, and adapter
  env defaults are now obsolete.

## MCP tools protocol change (rmcp client)
- Recent Codex CLI (rmcp 0.8.5, Codex v0.60.1) shifted stdio startup behavior.
  The client now uses a stricter framing path and can hang before sending
  `initialize` if env or piping differs.
- Fix/workaround applied: use the golden exec command with explicit env and no
  stray stdout; verified logs show `initialize` + `tools/list` reaching
  `task_registry` and the server responding.
- Additional issue surfaced after the handshake: OpenAI now rejects MCP tool
  names that contain dots. Tool names must match `^[a-zA-Z0-9_-]+$`. Our
  `task_registry` tools were renamed accordingly (e.g., `pm_assign_task`,
  `dev_task_update`, `pm_confirm_task`, `task_registry_health`).
- Action: keep tool names underscore/dash only, and continue launching MCP
  servers via the golden inline config so the rmcp client reliably sends the
  initial frames.

## Migration checklist
- Update any launcher code (e.g., `tools/codex_local_adapter.py`,
  backend helpers) to emit the golden `codex exec ... -c ...` flags rather than
  writing `config.toml` or `CODEX_CONFIG_TOML_BASE64`.
- Remove docs and templates that instruct copying or editing `config.toml`;
  replace with the golden inline command.
- Verify MCP connectivity with `RUST_LOG=rmcp=trace,... codex exec ...` and
  confirm `mcp: task_registry ready` appears in logs.
