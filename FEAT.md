Nope — `codex exec` (with or without `--json`) does **not** interpret `/` commands the way the interactive TUI does.

### What actually happens

* In the **interactive CLI** (`codex` with the TUI), typing `/review`, `/model`, `/approvals`, or a custom `/my-command` triggers the **slash-command system**: Codex looks up a built-in or a Markdown prompt file and injects that template.
* In **exec mode** (`codex exec "..."` / `codex e "..."`), the prompt string is sent as-is to the agent. The CLI does *not* parse `/COMMAND` as a slash command; it just becomes literal text in the user message.

There’s an open feature request from September 2025 specifically asking to “Support Slash Commands in `codex exec` Mode” because:

> *“Slash commands do not work in exec mode (or do not work in the way users expect)… `codex e "/COMMIT"` … does not seem to parse that as a slash command, but rather just interpret the raw text.”*

So:

* `codex exec --json "/review"` → **Codex sees a user message that literally starts with `/review`**, and you’ll just see normal agent behavior in the JSON event stream.
* `--json` only changes the **output format** (JSONL event stream such as `thread.started`, `item.completed`, etc.) — it doesn’t flip on slash-command parsing.

### If you want slash-command-like behavior in exec

Right now the ways to approximate it are:

* Call the **interactive TUI** for true `/` behavior, or
* Treat your “slash command” as a **regular prompt template** and inject it yourself in a wrapper (Node/Python) before invoking `codex exec` (or just use the SDK and bake those templates into your own tooling).

But as of now, there’s no supported way to run:

```bash
codex exec --json "/review"
```

and have that behave like hitting `/review` inside the interactive CLI.
