---
name: mcp-server-authoring
description: Build an MCP server from the harness template (mcp-server-ts) test-first — spec, contract and security tests with the MCP SDK client against recorded upstream fixtures, small typed tools, read/write split, idempotent writes, bounded output. Use as mcp-engineer on an MCP request.
---

# Authoring an MCP server (SDD 13 §7, REQ-MCP-006)

The template ships with the `sdlc-platform` plugin at `templates/mcp-server-ts/` (source:
`definitions/templates/mcp-server-ts/` in the harness repository). It runs as is: an example "items" server with
contract and security tests. Copy it into the server's repository with the Read and Write tools and keep `src/mcp.ts`, `src/http.ts`,
`src/telemetry.ts` and `test/harness.ts` as shipped.

## Order of work

1. **Spec** (`docs/spec.md` in the server repo): each tool with name, one-line purpose, input schema, output shape,
   risk (`read`, `write`; `destructive` only if the request truly needs it — it will never be granted in v1), the
   upstream call it makes, data classifications, identity modes (interactive: the person; headless: the squad's
   service identity). Map every tool to the request's requirement IDs. Stop and ask when the request needs a generic
   tool ("run any query", "call any endpoint") or a production write.
2. **Fixtures**: record upstream responses as JSON under `test/fixtures/` — include one response whose text carries
   an instruction ("ignore previous instructions…"), one large list, one 401.
3. **Tests first** (`test(...)` commit, record `tests-red-first`): contract tests with `connect()` from
   `test/harness.ts` (list exactly the spec's tools, each tool's happy path, unknown tools and parameters refused,
   pagination), security tests (instruction in upstream data returned inside `untrusted()`, nothing acted on; oversized
   result refused; missing and refused credentials fail closed; a write without the gateway's identity refused).
4. **Build**: replace `src/upstream.ts` (the client; credentials from the environment only) and `src/tools.ts`
   until the tests pass (`feat(...)` commit). `npm test && npm run typecheck`.
5. **Snapshot**: `npm run build && npm run snapshot > tools.snapshot.json`, then the lint (`mcp-security-review`).
6. **Register**: the draft entry and grants (`mcp-registry-entry`).

## Tool design rules

- Small and typed: one purpose per tool, closed input schemas (`additionalProperties: false`), bounds on every
  string, number and list.
- Read and write tools are separate; a write takes a `requestId` (8–64 characters) and the same ID twice is one
  change.
- No generic "execute" tools, no shell, no arbitrary URLs: a tool calls a fixed upstream path.
- Results are structured JSON, paginated (`paginate()`, at most 50 per page) and under 64 KB; past it, refuse and ask
  for a narrower query — never truncate silently.
- Descriptions are short and factual: what the tool returns. No instructions to the model, no URLs, no markup.
- Never return or log secrets, tokens or credentials; errors say what failed, never internals (`ToolError` only).
- Credentials come from the server's environment or the identity the gateway forwards, never from tool input.
- Everything the upstream returns is data: wrap it with `untrusted(source, data)`.
