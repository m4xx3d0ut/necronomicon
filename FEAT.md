codex exec options we want to support via "/" commands in chat when using codex-local provider:
```bash
┌──(.venv)─(m4xx3d0ut㉿h4ckt0p)-[~/git/core-dev-pm-chat-htmx]
└─$ codex exec --help
Run Codex non-interactively

Usage: codex exec [OPTIONS] [PROMPT] [COMMAND]

Commands:
  resume  Resume a previous session by id or pick the most recent with --last
  help    Print this message or the help of the given subcommand(s)

Arguments:
  [PROMPT]
          Initial instructions for the agent. If not provided as an argument (or if `-` is used), instructions are read from stdin

Options:
  -c, --config <key=value>
          Override a configuration value that would otherwise be loaded from `~/.codex/config.toml`. Use a dotted path (`foo.bar.baz`) to override
          nested values. The `value` portion is parsed as JSON. If it fails to parse as JSON, the raw string is used as a literal.

          Examples: - `-c model="o3"` - `-c 'sandbox_permissions=["disk-full-read-access"]'` - `-c shell_environment_policy.inherit=all`

  -i, --image <FILE>...
          Optional image(s) to attach to the initial prompt

  -m, --model <MODEL>
          Model the agent should use

      --oss


  -s, --sandbox <SANDBOX_MODE>
          Select the sandbox policy to use when executing model-generated shell commands

          [possible values: read-only, workspace-write, danger-full-access]

  -p, --profile <CONFIG_PROFILE>
          Configuration profile from config.toml to specify default options

      --full-auto
          Convenience alias for low-friction sandboxed automatic execution (-a on-failure, --sandbox workspace-write)

      --dangerously-bypass-approvals-and-sandbox
          Skip all confirmation prompts and execute commands without sandboxing. EXTREMELY DANGEROUS. Intended solely for running in environments that
          are externally sandboxed

  -C, --cd <DIR>
          Tell the agent to use the specified directory as its working root

      --skip-git-repo-check
          Allow running Codex outside a Git repository

      --output-schema <FILE>
          Path to a JSON Schema file describing the model's final response shape

      --color <COLOR>
          Specifies color settings for use in the output

          [default: auto]
          [possible values: always, never, auto]

      --json
          Print events to stdout as JSONL

      --experimental-json


      --include-plan-tool
          Whether to include the plan tool in the conversation

      --output-last-message <LAST_MESSAGE_FILE>
          Specifies file where the last message from the agent should be written

  -h, --help
          Print help (see a summary with '-h')

  -V, --version
          Print version
```

We suspect that some of these can be handles transparently to the user, "--json" for example is a constant.

Review the current state of codex-local slash commands and advise on a logica path to wire these up for any chat using codex-local as the provider.  Advise on optoins that are handled transparently to the user and those that require user interaction.


Implementation notes (2025-11-17)
----------------------------------

Phase 1–3 completed:

- New slash commands (room‑scoped settings):
  - `/profile <name>` – store Codex profile.
  - `/plan <on|off>` – toggle `--include-plan-tool`.
  - `/full-auto <on|off>` – toggle `--full-auto`.
  - `/danger <on|off|confirm>` – guarded toggle for
    `--dangerously-bypass-approvals-and-sandbox`.
  - `/config <k=v ...>` / `/config --clear` – list of extra `-c` overrides.
  - `/status` now shows Profile/Plan/Full‑auto/Danger/Config count.

- Local client payload extended (CodexLocalClient):
  - Sends `model`, `approvalPolicy`, `sandboxMode`, `profile`,
    `includePlanTool`, `fullAuto`, `dangerBypass`, `config` along with
    `message`, `workspace`, `threadId`.

- Local adapter flag mapping (tools/codex_local_adapter.py):
  - Maps payload to CLI: `-m`, `-a`, `-s`, `-p`, `--include-plan-tool`,
    `--full-auto`, `--dangerously-bypass-approvals-and-sandbox`, repeated
    `-c key=value`.
  - Automatically appends `--skip-git-repo-check` when the workspace has no
    `.git/` (unless already provided via `CODEX_FLAGS`).

Planned next (Phase 4–5)
------------------------

4) Image support for codex-local

- Chat UX:
  - Add `/image <path> [more paths]` to stage one‑turn images (stored in a
    transient room key, cleared after next turn).
  - Treat UI uploads with image mime types as staged images automatically.
- Client: include `images: ["path", ...]` in local payload.
- Adapter: map to CLI `-i FILE` (repeat for each staged image). Files are read
  from the workspace (or absolute paths if under `REPO_ROOT`).
- Status: show the count of staged images, not filenames (avoid log spam).

5) Testing

- Add unit tests under `tests/`:
  - Slash handlers: `/profile`, `/plan`, `/full-auto`, `/danger`, `/config`.
  - Client payload: assert keys are present for codex-local, and omitted for
    codex-api.
  - Adapter args: factor `_build_args` into a pure function and test mapping of
    each flag, including `--skip-git-repo-check` when `.git` is absent.
  - Danger flow: `/danger on` requires `/danger confirm`; ensure no dangerous
    flag without confirmation; switching provider resets danger to off.
- Avoid network or real CLI in tests; use dummy client and adapter stubs.
