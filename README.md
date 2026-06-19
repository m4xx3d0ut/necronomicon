# Necronomicon Agent PBX Web UI

<p align="center">
  <img src="docs/assets/necronomicon-pbx-web-ui.gif" alt="Necronomicon Agent PBX web UI showing agent roster, latest thread, delivery composer, campaigns, forks, queue, Joplin, PR and health panels" width="1200">
</p>

Necronomicon is now a host-served Agent PBX web UI. The active runtime is a
Starlette + HTMX backend-for-frontend that serves browser-safe PBX panels from
`server/app.py` through `server/pbx_app.py`, `server/pbx_client.py`, and
`server/pbx_delivery.py`. Local same-host tmux discovery, capture, and key
helpers live in `server/pbx_tmux.py`.

Agent PBX is the source of truth. The browser never receives `AGENT_PBX_TOKEN`;
all Agent PBX HTTP calls happen server-side and the UI only receives derived
snapshots, rendered fragments, and action results.

The old PM/DEV/Codex adapter/task-registry backend has been quarantined as
legacy runtime in `server/legacy_app.py`. Historical docs and helpers remain in
the repo for reference, but they are not the primary way to run Necronomicon.

## Quick Start

### One-line release install

When release artifacts are published, install the latest wheelhouse with:

```bash
curl -fsSL https://github.com/m4xx3d0ut/necronomicon/releases/latest/download/install-necronomicon.sh | sh
export AGENT_PBX_URL=http://127.0.0.1:8767
export AGENT_PBX_TOKEN=<server-side-token>
necronomicon-pbx-web
```

Set `NECRONOMICON_INSTALL_BASE_URL` when hosting the same artifacts somewhere
else.

### Install from downloaded artifacts

Download both release assets into the same directory:

```text
install-necronomicon.sh
necronomicon-wheelhouse.tar.gz
```

Then install from that local artifact directory:

```bash
chmod +x install-necronomicon.sh
NECRONOMICON_INSTALL_BASE_URL="file://$(pwd)" ./install-necronomicon.sh
necronomicon-pbx-web
```

The installer uses the active virtual environment when `VIRTUAL_ENV` is set.
Otherwise it creates a standalone venv under
`${XDG_DATA_HOME:-~/.local/share}/necronomicon` and writes a
`necronomicon-pbx-web` wrapper to `~/.local/bin`.

### Build and install from a local wheelhouse

```bash
scripts/build_wheelhouse.sh --out dist/necronomicon-wheelhouse
python -m venv .venv
source .venv/bin/activate
python -m pip install --no-index --find-links dist/necronomicon-wheelhouse necronomicon
necronomicon-pbx-web
```

The build script also writes `dist/necronomicon-wheelhouse.tar.gz` and
`dist/install-necronomicon.sh` for release upload.

Release bundles should include:

```text
install-necronomicon.sh
necronomicon-wheelhouse.tar.gz
```

Versioned GitHub releases are published by pushing a `v*` tag to GitHub after
updating `pyproject.toml`. The release workflow verifies that the tag matches
the package version, builds the wheelhouse, and uploads both assets to that
tag's GitHub release:

```bash
git tag v0.1.0
git push github v0.1.0
```

### Source checkout

Install the Python app dependencies:

```bash
python3 -m venv .venv
.venv/bin/pip install -U pip
.venv/bin/pip install -e '.[dev]'
```

Start or verify the Agent PBX daemon on the same host, then run the web UI:

```bash
export AGENT_PBX_URL=http://127.0.0.1:8767
export AGENT_PBX_TOKEN=<server-side-token>
export AGENT_PBX_OPERATOR_ID=web-operator
export PBX_HOST_ID=<same-host-id-used-by-pbx-forks>

make dev-backend
```

The app binds to `BACKEND_HOST` and `BACKEND_PORT` from the environment
(`0.0.0.0:8800` by default). Open `http://localhost:8800`.

Optional hardening:

```bash
export BASIC_AUTH_USER=operator
export BASIC_AUTH_PASS=<password>
export CORS_ALLOW_ORIGINS=http://localhost:8800
export PBX_UI_REFRESH_SECONDS=12
export PBX_TMUX_REFRESH_SECONDS=4
export PBX_TMUX_CAPTURE_LINES=200
```

## What The UI Provides

- Agent roster with status, project, action-required, queue, and star badges.
- Latest/thread panel backed by `GET /v1/agents/{agent_id}/thread`.
- Delivery composer with `auto`, `tmux`, and `queue` modes.
- Direct tmux pane discovery, manual pane selection, detach/disable controls,
  live pane capture, and safe Escape/Ctrl-C helpers.
- Plan option dispatch when an agent report requests operator input.
- Campaign and assignment panels for follow-up, report, and finish actions.
- Forks/DAG visibility, including tmux pane and host metadata.
- Queue/nohup visibility without polling as caller agents.
- Joplin status and document creation.
- Read-only PR and issue context lookup.
- PBX health/admin panel with token configured state, daemon URL, fetch errors,
  and deferred parity gaps.
- Delivery audit panel showing sent/queued/fallback results, target pane,
  fallback reason, and timestamp.

## Delivery Semantics

`auto` delivery matches the Agent PBX TUI behavior:

- Same-host, report-mode forks with valid tmux pane metadata receive direct tmux
  input by default.
- Direct tmux sends use TUI-compatible buffer paste, bracketed paste by default,
  and a separate Enter submit. `PBX_WEB_TMUX_BRACKETED_PASTE=0` disables
  bracketed paste if a host needs the escape hatch.
- Nohup, non-local, missing pane, non-report-mode, or explicit `queue` delivery
  uses the Agent PBX queue.
- Explicit `tmux` falls back to queue when tmux is not usable.
- If a tmux command fails, the web UI queues the command and reports the
  fallback status in the action result.
- Web-originated direct tmux sends are visible in the local Delivery Audit panel
  and are best-effort recorded to PBX as operator reports. PBX queue and
  campaign paths keep their normal PBX command/campaign history.
- The web UI never polls as callers in report mode. `/events/pbx` is only
  browser-side derived snapshot refresh; caller command pickup remains explicit
  nohup behavior owned by Agent PBX sessions.

## Agent PBX HTTP Integration

The PBX HTTP client prefers the daemon's versioned `/v1` routes:

- `GET /v1/agents`
- `GET /v1/agents/{agent_id}/thread?limit=N`
- `POST /v1/commands` with JSON fields `agent_id`, `type`, and `payload`
- `GET /v1/operator/campaigns`
- `GET /v1/operator/forks`
- `POST /v1/operator/campaigns/{campaign_id}/followups`
- `POST /v1/operator/campaigns/{campaign_id}/assignments/{assignment_id}/report`
- `POST /v1/operator/campaigns/{campaign_id}/finish`
- `GET /v1/joplin/status`
- `POST /v1/joplin/documents`
- `GET /v1/agents/{agent_id}/pull-requests/{number}`
- `GET /v1/agents/{agent_id}/issues/{number}`

Thread responses may be returned by Agent PBX as a plain list. Necronomicon
normalizes that shape to `{agent_id, events}` for templates and tests.

## Detailed Usage

See [docs/AGENT_PBX_WEB_UI.md](docs/AGENT_PBX_WEB_UI.md) for the full operator
guide, including setup, panel usage, delivery resolution, validation commands,
and deferred parity gaps.

## Validation

Focused PBX validation:

```bash
python -m py_compile server/app.py server/pbx_app.py server/pbx_client.py server/pbx_delivery.py server/pbx_tmux.py
PYTHONPATH="$PWD/.venv/lib/python3.10/site-packages" python -m pytest -q tests/test_pbx_client.py tests/test_pbx_delivery.py tests/test_pbx_tmux.py tests/test_pbx_app.py
git diff --check
```

`tests/test_pbx_app.py` and dev-server rendering require `jinja2` and the
Starlette form/test dependencies from `pyproject.toml`.

## Legacy Notes

Legacy PM/DEV orchestration, Codex adapters, task-registry MCP routes, local
chat/task database authority, apply/auth flows, provider settings, and PM
workspaces are no longer the active runtime path. Use the PBX web UI for current
operator work.

## License

Apache License 2.0. See [LICENSE](LICENSE).
