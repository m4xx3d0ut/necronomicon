# Codex v0.60.1 Upgrade Review

Context: we pulled `src/codex` at rust-v0.60.1 (Cargo version 0.60.1). The app’s
default provider remains `codex-local`, which shells out to `codex exec --json`
via `tools/codex_local_adapter.py`. The Node adapter (`codex-adapter/`) still
uses the JS SDK for the non-local path.

## Findings

- **Approval flag removed; exec now hard‑codes “never ask”.**
  - The exec CLI no longer exposes `-a/--ask-for-approval` (see
    `exec/src/cli.rs:6-88`), yet `run_main` forces
    `approval_policy: Some(AskForApproval::Never)` in the overrides
    (`exec/src/lib.rs:215-234`).
  - Our codex-local adapter still injects `-a <policy>` for every call
    (`tools/codex_local_adapter.py:182-205`). With v0.60.1 this will either
    fail to parse (clap “unexpected argument”) or, if removed, will silently run
    with approvals disabled. Either way the expected `/approvals` room setting
    is ignored.

- **Plan tool flag unsupported + plan updates not surfaced.**
  - Plan inclusion is treated as unsupported for ≥0.60.0
    (`tools/codex_local_adapter.py:91-109`), returning 400 whenever
    `includePlanTool` is true. Our backend defaults it on
    (`server/app.py:736-742`) and turns it on for PM→DEV handoffs, so local
    runs will error unless the env override disables the plan tool.
  - When plans do execute, v0.60.1 emits them as `todo_list` items
    (`exec/src/event_processor_with_jsonl_output.rs:396-428`), but neither
    adapter renders that type: `_map_event` drops it
    (`tools/codex_local_adapter.py:243-289`) and `emitItem` ignores it
    (`codex-adapter/src/index.js:287-329`). Result: no plan/todo visibility.

- **`--json` stream no longer carries command output deltas.**
  - JSON output translates `ExecCommandBegin/End` only
    (`exec/src/event_processor_with_jsonl_output.rs:260-394`) and never maps
    `ExecCommandOutputDelta`, even though the protocol still emits it; the
    human renderer still handles deltas (`exec/src/event_processor_with_human_output.rs:552`).
  - Impact: our SSE adapters (which rely on `--json`) will show command start
    and the final aggregated output only. Long-running commands appear idle and
    tests that expect streamed stdout will fail.

- **New item types (MCP/web search/todo) are dropped by our adapters.**
  - v0.60.1 emits `mcp_tool_call`, `web_search`, and `todo_list` items
    (`exec/src/exec_events.rs:56-112`, `exec/src/event_processor_with_jsonl_output.rs:227-322,396-428`).
  - `codex_local_adapter` and `codex-adapter` only forward agent_message,
    reasoning, command_execution, file_change, and error
    (`tools/codex_local_adapter.py:243-374`, `codex-adapter/src/index.js:287-329`).
    Tool calls/search results/plans are invisible to the UI.

- **Usage events are emitted differently; local path discards them.**
  - Token usage now arrives on `turn.completed` (`exec/src/event_processor_with_jsonl_output.rs:435-462`).
  - The Node adapter forwards that as `usage`
    (`codex-adapter/src/index.js:157-185`), but the local adapter drops the
    event (`tools/codex_local_adapter.py:243-253`), so codex-local runs no
    longer expose usage metrics.

- **Version skew: SDK still 0.58.0.**
  - `codex-adapter/package.json` pins `@openai/codex-sdk` `^0.58.0`, while the
    embedded source/binary we’re targeting is 0.60.1. Any event-schema or
    option changes between those versions won’t be reflected in the adapter.

## Potential impact

- Codex-local is currently broken or unsafe around approvals: either every
  invocation fails on an unknown `-a` flag or it auto-approves unexpectedly.
- Plan tool is effectively disabled by the version guard; even if enabled the
  UI won’t show plan/todo updates.
- Users lose real-time feedback for shell commands; long tasks look stalled.
- MCP/web-search outputs (including task_registry tool results) won’t reach the
  UI when running through `codex exec --json`.
- Token usage telemetry is missing for codex-local runs.

## Suggested remediation (no code applied)

1) Stop passing `-a` in the local adapter and, if approvals are needed, set
   `-c approval_policy="on-request"` (or similar) until the CLI re-exposes a
   flag.
2) Default `CODEX_INCLUDE_PLAN_TOOL=0` for codex-local, and add handling for
   `todo_list` items in both adapters before re-enabling.
3) Forward `ExecCommandOutputDelta` in the JSON renderer (or surface deltas via
   a new item.updated event) so streaming output returns.
4) Map `mcp_tool_call`/`web_search`/`todo_list` items to UI-friendly events in
   both adapters.
5) Bump `@openai/codex-sdk` to >=0.60.x to match the running binary and event
   schema.
