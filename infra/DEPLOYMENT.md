# Production Deployment Cheatsheet

This app is two long-lived services (FastAPI + codex-adapter) that share the same `$HOME/.codex` credentials. Keep both daemons on the same host so the adapter can reuse the CLI login and FastAPI can reach it over `localhost`.

## 1. Prerequisites
- Install the Codex CLI on the host and run `codex auth login --api-key sk-...` once. That writes a reusable `~/.codex/auth.json` entry.
- Run the web UI, click **Codex Auth**, or SSH in and repeat `codex auth login` whenever tokens expire.
- Avoid exporting `OPENAI_API_KEY` globally; only set it for processes that intentionally override the CLI token. A stray key causes the adapter SDK to hit the wrong org and every turn fails.
- Install Node 20+ and Python 3.11+. Create a dedicated Unix user if you need perms isolation; that user’s `$HOME` should own `~/.codex` and the repo checkout.

## 2. Environment
- Clone the repo (e.g., `/opt/core-dev-pm-chat-htmx`).
- `make setup` once to build the virtualenv.
- `cd codex-adapter && npm install --production` (or run `make dev` once to warm the modules cache).
- Copy `config/.env.example` to `/etc/core-dev/.env` (or similar) and fill in:
  - `BACKEND_HOST=127.0.0.1`, `BACKEND_PORT=8800` (or whatever your reverse proxy forwards to).
  - `CODEX_ADAPTER_URL=http://127.0.0.1:8787` so the backend only talks to localhost.
  - Leave `OPENAI_API_KEY` unset unless you need to override the CLI login.
- Optional hardening:
  - `BASIC_AUTH_USER/PASS` for simple HTTP auth.
  - `SSE_ALLOWED_ORIGINS` or reverse proxy ACLs for SSE.

## 3. Systemd Units
Example unit files (adjust paths and user/group):

`/etc/systemd/system/codex-adapter.service`
```
[Unit]
Description=Codex Adapter (Node)
After=network.target

[Service]
Type=simple
WorkingDirectory=/opt/core-dev-pm-chat-htmx/codex-adapter
EnvironmentFile=/etc/core-dev/.env
Environment=REPO_ROOT=/opt/core-dev-pm-chat-htmx
ExecStart=/usr/bin/env NODE_ENV=production npm run start
Restart=on-failure
User=coredev
Group=coredev

[Install]
WantedBy=multi-user.target
```

`/etc/systemd/system/core-dev-app.service`
```
[Unit]
Description=Core Dev/PM Chat (FastAPI)
After=network.target codex-adapter.service
Requires=codex-adapter.service

[Service]
Type=simple
WorkingDirectory=/opt/core-dev-pm-chat-htmx
EnvironmentFile=/etc/core-dev/.env
ExecStart=/opt/core-dev-pm-chat-htmx/.venv/bin/uvicorn server.app:app --host 127.0.0.1 --port 8800
Restart=on-failure
User=coredev
Group=coredev

[Install]
WantedBy=multi-user.target
```
Run `systemctl enable --now codex-adapter core-dev-app` to start both.

## 4. Networking & Proxy
- Bind both services to `127.0.0.1`. Only expose FastAPI via nginx/Caddy/Traefik.
- Reverse proxy snippets should:
  - Pass `/events/*` and `/ui/*` SSE responses with `proxy_http_version 1.1` and `Connection keep-alive` headers.
  - Increase timeouts (`proxy_read_timeout 600s`) so long Codex runs stay open.
  - Forward `X-Forwarded-Proto`/`Host` so HTMX absolute links work.

## 5. Verifying the Deployment
1. `systemctl status codex-adapter core-dev-app` — both should be `active (running)`.
2. `curl -sf http://127.0.0.1:8787/health` — expect `{ "status": "ok", ... }`.
3. `make smoke-codex CODEX_ADAPTER_URL=http://127.0.0.1:8787` from the repo root. If CLI auth or env is broken, this command fails immediately and prints the adapter’s SSE error.
4. Load the UI via HTTPS and send a `/status` message to confirm SSE streaming works end-to-end.

## 6. Patching & Restarts
- Pull new commits and rerun `npm install` if `codex-adapter/package.json` changed.
- `systemctl restart codex-adapter core-dev-app` after each deploy.
- Keep an eye on `journalctl -u codex-adapter -u core-dev-app -f` while testing.

## 7. Disaster Recovery Tips
- `make reset-db` wipes history/transcripts if you need a clean slate (backs up first, if you change the target dir).
- Take periodic copies of `var/data.db` and `agents/transcripts/` for audits.
- If Codex CLI tokens go stale, run `sudo -u coredev codex auth login` (or use the UI button) and re-run the smoke test before re-enabling production traffic.
