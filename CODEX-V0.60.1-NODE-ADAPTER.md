# Codex v0.60.1 – Node adapter remediation plan

Status: TODO (blocking v0.60.1 parity for JS path)

## Why
- We upgraded the embedded Codex binary/source to 0.60.1, but the Node adapter
  still ships the 0.58.x SDK and only forwards legacy item types.
- New event types (`mcp_tool_call`, `web_search`, `todo_list`, updated usage on
  `turn.completed`) are silently dropped, so MCP/search/todo output never
  reaches the UI when running through the JS adapter.

## Plan (Node adapter)
1. Bump `@openai/codex-sdk` to `^0.60.1` in `codex-adapter/package.json` and
   regenerate lockfile.
2. Extend `codex-adapter/src/index.js` event mapper:
   - Forward `item.started/updated/completed` payloads for `mcp_tool_call`,
     `web_search`, and `todo_list` as UI `tool` / `plan` equivalents (match the
     local adapter shape).
   - Surface `turn.completed` usage as `usage` event (already partially present;
     validate schema vs 0.60.1).
3. Add a minimal UI-visible mapping for streamed command output (once upstream
   JSON renderer streams deltas; see item 1 in “Next steps”).
4. Tests:
   - Add fixture JSON lines covering new item types and assert emitted SSE
     events.
   - Verify usage event is forwarded.
5. Ship alongside python/local changes to keep both adapters aligned.

## Parity checklist
- [ ] SDK version >= 0.60.1
- [ ] MCP tool calls forwarded
- [ ] Web search forwarded
- [ ] Todo/plan forwarded
- [ ] Usage forwarded
- [ ] Command output deltas forwarded (after CLI fix)
