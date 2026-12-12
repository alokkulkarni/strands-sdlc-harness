#!/usr/bin/env node
// `mcp-example [--http [--host <h>] [--port <n>] [--allowed-hosts a,b]] | --snapshot`: stdio by default (a local
// dev loop), streamable HTTP behind the gateway, or the tool snapshot for the registry (governance/mcp-tools/<id>.json).
// Upstream settings come from the environment: UPSTREAM_URL, UPSTREAM_TOKEN; behind the gateway the acting identity
// arrives as a bearer token that MCP_IDENTITY_TOKENS maps (`token=identity,…`), so the server never trusts a name
// from tool input.
import { StdioServerTransport } from "@modelcontextprotocol/sdk/server/stdio.js";
import { startHttp, tokenIdentities } from "./http.js";
import { createMcpServer, snapshot, type CallInfo } from "./mcp.js";
import { exportSpan } from "./telemetry.js";
import { SERVER_INFO, tools } from "./tools.js";
import { httpUpstream } from "./upstream.js";

const arg = (name: string): string | undefined => {
  const i = process.argv.indexOf(name);
  return i > 0 ? process.argv[i + 1] : undefined;
};
const defs = tools(
  httpUpstream(process.env["UPSTREAM_URL"] ?? "http://127.0.0.1:1", process.env["UPSTREAM_TOKEN"]),
);
const span = (attribution: Record<string, string>) => (c: CallInfo) =>
  void exportSpan({ service: SERVER_INFO.name, ...c, attribution });

if (process.argv.includes("--snapshot")) {
  process.stdout.write(
    `${JSON.stringify(snapshot(SERVER_INFO, defs, new Date().toISOString().slice(0, 10)), null, 2)}\n`,
  );
} else if (process.argv.includes("--http")) {
  const auth = process.env["MCP_IDENTITY_TOKENS"]
    ? tokenIdentities(process.env["MCP_IDENTITY_TOKENS"])
    : undefined;
  const server = await startHttp({
    serve: (ctx) => createMcpServer(SERVER_INFO, defs, ctx, span(ctx.attribution)),
    host: arg("--host") ?? "127.0.0.1",
    port: Number(arg("--port") ?? 7430),
    allowedHosts: (arg("--allowed-hosts") ?? "").split(",").filter(Boolean),
    ...(auth ? { authenticate: auth } : {}),
  });
  process.stderr.write(`${SERVER_INFO.name} on http://${server.host}:${server.port}/mcp\n`);
} else {
  await createMcpServer(SERVER_INFO, defs, { attribution: {} }, span({})).connect(
    new StdioServerTransport(),
  );
}
