# DEV0: FastAPI middleware (repo=fastapi-mw)

## Scaffold clean FastAPI service
- Repo may be empty or contain stray files; if files exist, review them then
  update/create/overwrite or use as is if feature complete. Do not ask for guidance.
- Keep code under `fastapi_app/` and ensure tests run offline.
- Create package `fastapi_app/app/main.py` with FastAPI app and `GET /health`
  returning `{ "status": "ok" }`.
- Add `if __name__ == "__main__": uvicorn.run(..., host="0.0.0.0", port=8000, reload=True)`.
- Add `requirements.txt` with pinned `fastapi`, `uvicorn[standard]`, `pytest`.
- Add `Makefile` targets: `make dev` (uvicorn reload), `make test` (pytest),
  `make lint` (placeholder OK if no ruff install available).

## Implement request logging middleware
- Middleware must capture method, path, status, duration (ms), request id, user
  id (from auth stub). Log to stdout as a single line per request.
- Tests: async client hits `/health` and a 404; assert log text contains fields.

## Add auth stub hook
- Dependency/middleware reads `Authorization: Bearer <id>`; sets
  `request.state.user=<id>` else `anonymous`. Invalid header -> 401 JSON error.
- Tests cover valid token, missing header, malformed header.

## Repo hygiene
- Add `README.md` with how to run and test.
- Keep code formatted (Black-compatible) and ≤88 chars/line.

---
# DEV1: Node client SDK (repo=node-sdk)

## Scaffold clean Node project
- Repo may have stray files; ignore/overwrite as needed. Assume no npm install
  available. Create files with pinned versions but do not fetch packages. Use
  built-in fetch.
- `package.json` (type: module) with scripts: `lint`, `fmt`, `test`, `build`
  (copy `src` to `dist`). Add devDeps versions (eslint, prettier, vitest) and
  note install required later in README.
- Add `src/index.js` exporting `createClient` factory.

## Implement middleware client wrapper
- `createClient({ baseUrl, apiKey, timeoutMs=5000 })` -> `{ get, post }` that
  adds `Authorization: Bearer <apiKey>`, uses AbortController for timeout, and
  returns `{ data, status }`; on non-2xx throw `{ status, message, body }`.
- Retry up to 3x on 5xx with exponential backoff.

## Add integration-ready sample + tests
- `examples/health.js` hitting `/health` (baseUrl from env) logs result.
- `tests/client.test.js` (vitest) mocking fetch: success, 401, 500 w/ retry count.

---
# PM: INTEG TEST
## Wire Node SDK to FastAPI middleware
- Treat Node SDK build output as the `src` folder (no npm install). Copy it into
  the FastAPI project at `fastapi_app/app/clients/sdk`.
- Start FastAPI locally (`python -m uvicorn fastapi_app.app.main:app --reload`)
  and call `/health` through the copied SDK using a local fetch/http client.
- Verify the auth stub sets `request.state.user` from `Authorization: Bearer X`
  and the logging middleware emits the request line.
- Report results with log snippets and include `[task:8] done` plus one-line
  summary when finished.
