# mcp-server-ts — the harness MCP server template

The starting point `mcp-engineer` uses to build a missing MCP server (SDD 13 §7, REQ-MCP-006). It runs as is: an
example "items" server with two read tools and one write tool, its contract and security tests, a distroless
Dockerfile and a tool snapshot for the registry.

## Use it

1. Copy this directory into the server's repository (`<owner>/mcp-<name>` or the `mcp-servers` monorepo) and rename
   `mcp-example` in `package.json` and `src/tools.ts` (`SERVER_INFO`).
2. Write the spec (tools, risk classes, data, identity modes, upstream calls), then the failing contract and
   security tests against recorded upstream fixtures (`test/fixtures/`). Commit them (`test(…)`).
3. Replace `src/upstream.ts` with the upstream client and `src/tools.ts` with the tools, until the tests pass.
4. `npm run build && npm run snapshot > tools.snapshot.json`; `harness mcp lint tools.snapshot.json` (the
   tool-description lint) and `harness mcp validate` on the draft registry entry.
5. The release step builds and signs the image (`docker build`), and records its digest and SBOM.

## What the template gives you (keep these files as shipped)

| File | What it does |
|------|--------------|
| `src/mcp.ts` | The server: input validation (closed JSON Schemas), structured and size-bounded results, `paginate()`, `untrusted()` for upstream content, errors without internals, one span per call |
| `src/http.ts` | Streamable HTTP behind the gateway: loopback by default, authentication required beyond it, Host and Origin checks, body cap, `/healthz`, `x-harness-*` attribution passed to tools as data |
| `src/telemetry.ts` | OpenTelemetry: one OTLP/HTTP span per tool call when `OTEL_EXPORTER_OTLP_ENDPOINT` is set |
| `test/harness.ts` | The MCP SDK client connected in memory, for contract tests |

## Rules (skill `mcp-server-authoring`)

Small, typed tools; read and write tools separate; no generic "execute" tools; idempotent writes with request IDs;
descriptions short and factual with no instructions to the model; never return or log secrets; credentials from the
environment or the gateway, never from tool input; upstream content marked as data.
