# Necronomicon Web UI / Agent PBX TUI Parity

This matrix tracks the host-served Necronomicon PBX web UI against the Agent
PBX Textual TUI. Status values are:

- `complete`: implemented in the web UI with matching semantics.
- `partial`: usable, but missing part of the TUI behavior.
- `missing`: not yet implemented.
- `deferred`: intentionally held for a PBX API or product decision.
- `not planned`: intentionally outside the web UI boundary.

## Matrix

| Capability | TUI Behavior | Web Status | Target |
| --- | --- | --- | --- |
| PBX source of truth | Reads agents, reports, commands, campaigns, forks, and tool context from PBX. | complete | Done |
| Browser token safety | TUI stores token locally; web must keep it server-side. | complete | Done |
| Agent roster | Lists agents, status, project, queue counts, action-required state. | complete | Done |
| Latest/thread | Shows latest report and normalized thread items. | complete | Done |
| Derived event refresh | TUI streams `/v1/events/stream`; web has snapshot SSE polling. | partial | Stage 7 docs |
| Direct tmux send | Uses buffer paste, bracketed paste by default, separate Enter submit. | complete | Stage 1 done |
| Delivery modes | `auto`, `tmux`, and `queue`; auto tmux for local report-mode, queue for nohup. | complete | Stage 1 done |
| Tmux failure fallback | Tmux failure becomes exactly one queued command with fallback metadata. | complete | Stage 1 done |
| Direct-send audit | TUI records sent commands/events when PBX operator service owns tmux. | partial | Web local ledger plus PBX report audit |
| Pane discovery | Lists panes and scores cwd/project/agent matches. | complete | Stage 2 done |
| Pane controls | Auto-match, select pane, detach pane, per-agent direct toggle. | complete | Web-process state |
| Pane availability reasons | Shows no-pane, ambiguous, nonlocal, nohup, disabled, invalid metadata. | complete | Stage 2 done |
| Live tmux capture | Captures pane output, shows active/idle/stale/unavailable liveness. | complete | Stage 3 done |
| Capture settings | Configurable refresh interval and capture line limits. | complete | Stage 3 done |
| Direct key helpers | Safe helpers for Escape and Ctrl-C. | complete | Stage 4 done |
| Slash commands | Free-form slash command passthrough to direct tmux/queue. | complete | Stage 4 done |
| Slash command catalog | TUI catalog/shortcuts for known slash actions. | deferred | PBX API needed |
| Plan options | Render needs-input and send selected plan option. | complete | Stage 5 done |
| Delivery result states | Sent via tmux, queued, queued after fallback, failed. | complete | Stage 6 done |
| Campaigns | List campaigns and assignments, send follow-up, report assignment, finish. | complete | Done |
| Forks/DAG | List forks and DAG edges. | complete | Done |
| Queue/nohup visibility | Shows queue counts and nohup mode without caller polling. | complete | Done |
| Joplin status/document | Shows status and creates scoped documents. | complete | Done |
| Joplin advanced note/log flows | TUI can browse/edit/copy/sync some note flows. | deferred | PBX API/web UX needed |
| PR context | Read-only PR detail context lookup. | complete | Done |
| PR prompt flows | Review/validation prompt helpers. | complete | Stage 5 done |
| PR merge/comment | TUI has gated mutation endpoints. | deferred | PBX API/safety decision |
| Issue context | Read-only issue detail context lookup. | complete | Done |
| Issue prompt flows | Mitigation prompt helper. | complete | Stage 5 done |
| Issue clear/close | TUI has gated mutation endpoint. | deferred | PBX API/safety decision |
| Star/dismiss mutation | TUI can mutate roster visibility. | deferred | PBX API/safety decision |
| PBX health/admin | Shows daemon URL, token configured state, errors, deferrals. | complete | Done |
| Local security notes | Documents same-host tmux and LAN/browser boundary. | complete | Stage 7 done |

## Deliberate Bounds

The web UI must not poll as caller agents in report mode. Browser refresh,
SSE, and tmux capture are derived operator views only. Caller command pickup
remains the explicit nohup polling behavior owned by Agent PBX sessions.

Direct local tmux support is a host-served web feature. It is only eligible for
same-host report-mode targets with valid pane metadata or a unique discovered
pane. Nonlocal, nohup, disabled, ambiguous, or unavailable panes route to PBX
queue fallback.

PBX remains authoritative. Any local web-only state, such as transient pane
selection and direct-mode toggles, is bounded to the running web process unless
PBX exposes persistence APIs for those preferences.
