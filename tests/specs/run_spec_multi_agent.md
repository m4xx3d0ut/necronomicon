# DEV0: FastAPI middleware (repo=fastapi-mw)
## Scaffold clean FastAPI service
- Create a new repo folder and init FastAPI with minimal app and health route.
- Add uvicorn dev entrypoint and requirements file.
## Implement request logging middleware
- Add middleware capturing method, path, status, duration; log to stdout.
- Cover happy/error paths with pytest in the repo.
## Add auth stub hook
- Add dependency or middleware stub that checks Authorization header and sets
  request.state.user (fake user id from header); include tests.

---
# DEV1: Node client SDK (repo=node-sdk)
## Scaffold clean Node project
- Init npm package (ESM) with lint/format scripts and basic build.
- Add HTTP client with configurable base URL and timeout.
## Implement middleware client wrapper
- Expose `createClient({ baseUrl, apiKey })` that adds Authorization header.
- Add retry (3x) on 5xx and surface structured errors.
## Add integration-ready sample
- Provide example usage script hitting `/health` and `/echo` endpoints; add
  vitest covering success + error path (mock fetch).

---
# PM: INTEG TEST
## Wire Node SDK to FastAPI middleware
- Copy/point Node SDK build output into FastAPI project (e.g., `app/clients/sdk`).
- Run FastAPI app locally and exercise SDK sample against middleware; verify
  auth stub sets request.state.user and logging middleware records the call.
- Report results and paste log excerpts; note follow-ups if failures occur.
