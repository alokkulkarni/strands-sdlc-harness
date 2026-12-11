#!/usr/bin/env node
// `mock-jira-mcp [--host h] [--port n] [--allowed-hosts a,b] [--variant default|new-tool|changed-description]
// [--snapshot]`. Tokens from MOCK_JIRA_TOKENS (`token=accountId,…`, generated per run, never committed); the admin
// identity for /_audit from MOCK_JIRA_ADMIN (default `admin`); projects' versions from MOCK_JIRA_VERSIONS
// (`ACC=v1,v2;CARDS=v1`).
import {
  jiraTools,
  newStore,
  parseVersions,
  SERVER_INFO,
  snapshot,
  startMockJira,
  VARIANTS,
  type Variant,
} from "./index.js";

const arg = (name: string): string | undefined => {
  const i = process.argv.indexOf(name);
  return i > 0 ? process.argv[i + 1] : undefined;
};
const variant = (arg("--variant") ?? process.env["MOCK_JIRA_VARIANT"] ?? "default") as Variant;
if (!VARIANTS.includes(variant)) {
  process.stderr.write(`mock-jira-mcp: unknown variant ${variant}\n`);
  process.exit(2);
}
if (process.argv.includes("--snapshot")) {
  const snap = snapshot(
    SERVER_INFO,
    jiraTools(newStore(), variant),
    new Date().toISOString().slice(0, 10),
  );
  process.stdout.write(`${JSON.stringify(snap, null, 2)}\n`);
} else {
  const tokens = process.env["MOCK_JIRA_TOKENS"] ?? "";
  if (!tokens) {
    process.stderr.write("mock-jira-mcp: MOCK_JIRA_TOKENS is required (token=accountId,…)\n");
    process.exit(2);
  }
  const s = await startMockJira({
    host: arg("--host") ?? "127.0.0.1",
    port: Number(arg("--port") ?? 7430),
    allowedHosts: (arg("--allowed-hosts") ?? "").split(",").filter(Boolean),
    tokens,
    adminIdentity: process.env["MOCK_JIRA_ADMIN"] ?? "admin",
    variant,
    versions: parseVersions(process.env["MOCK_JIRA_VERSIONS"]),
  });
  process.stderr.write(`mock-jira-mcp (${variant}) on http://${s.host}:${s.port}/mcp\n`);
}
