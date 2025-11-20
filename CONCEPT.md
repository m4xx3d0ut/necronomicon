# Concept

An HTMX + SSE chat workspace with two personas (PM and Dev). Supports OpenAI (and other providers), a Codex CLI adapter for code operations, and future Gemini/VLLM adapters via a common provider interface.

## Goals
- Upload Markdown specs → extract atomic tasks → orchestrate delivery to Dev.
- Stream back model tokens, tool runs, and patch diffs in a unified timeline.
- Browse repo files, inject snippets into chat, and safely apply patches.

## Agents
- Dev Agent: runs inside the project path, executes Codex commands, streams logs/patches, and exposes slash commands (e.g., `/open`, `/apply`).
- PM Agent: server‑side orchestrator that parses specs into tasks, dispatches to Dev, tracks structured `dev.task_update` state (legacy `[task:N] done` tokens remain as a fallback), retries on failure, and provides an admin/tasks dashboard.

## MCP & Integrations
- Global MCP connections plus per‑agent MCP; adapters exposed back to the UI.
- Plan to expose the app itself as an MCP endpoint for other tools.

## Filesystem & Remotes
- Expose server‑hosted git directories to the UI; support SSHFS‑mounted repos.
- UI for configuring SSH public key and SSH connection details (future).

## UI & Layout
- Responsive design: side‑by‑side PM/Dev panes on desktop; tabs on mobile.
- Left rail: project chats and git directory browser.
- Header/footer with key actions, status chips, and help links.

## Requirements & Safety
- Simulated apply by default; opt‑in Real Apply with explicit env flags and allow/deny command lists.
- Sanitize user inputs (prompts, paths). Validate CORS/SSE headers.
