// mock-jira-mcp: the Jira stand-in for every automated Jira test (Q-07, M15 onwards). See jira.ts.
import { tokenIdentities, startHttp, type HttpServer } from "./template/http.js";
import { createMcpServer, type CallInfo } from "./template/mcp.js";
import { exportSpan } from "./template/telemetry.js";
import { audited, jiraTools, newStore, SERVER_INFO, type JiraStore, type Variant } from "./jira.js";

export { audited, jiraTools, newStore, parseJql, seed, SERVER_INFO } from "./jira.js";
export type { AuditRecord, Issue, JiraStore, Page, Variant, WriteRecord } from "./jira.js";
export { createMcpServer, snapshot } from "./template/mcp.js";

export interface MockJiraOptions {
  host?: string;
  port?: number;
  allowedHosts?: string[];
  /** `token=accountId,…`: the bearer tokens the gateway forwards and whom each acts as. */
  tokens: string;
  /** `GET /_audit` and `GET /_state` need this identity (an entry of `tokens`, e.g. `admin`). */
  adminIdentity?: string;
  variant?: Variant;
  store?: JiraStore;
  /** Each project's versions (Jira > Releases), e.g. a release's fix version (M16e-2d). */
  versions?: Record<string, string[]>;
}

/** `PROJECT=v1,v2;PROJECT2=v3` (MOCK_JIRA_VERSIONS) → each project's versions; malformed entries are skipped. */
export function parseVersions(spec: string | undefined): Record<string, string[]> {
  const out: Record<string, string[]> = {};
  for (const part of (spec ?? "").split(";")) {
    const [project, list] = part.split("=");
    const names = (list ?? "").split(",").filter((v) => /^[\w.-]{1,100}$/.test(v));
    if (project && /^[A-Z][A-Z0-9]{1,9}$/.test(project) && names.length) out[project] = names;
  }
  return out;
}

export const VARIANTS: readonly Variant[] = ["default", "new-tool", "changed-description"];

/** Starts the mock over streamable HTTP; every request needs a known bearer token (the forwarded identity). */
export async function startMockJira(
  o: MockJiraOptions,
): Promise<HttpServer & { store: JiraStore }> {
  const store = o.store ?? newStore();
  if (o.versions) Object.assign(store.versions, o.versions);
  const tools = audited(store, jiraTools(store, o.variant ?? "default"));
  const admin = o.adminIdentity ?? "admin";
  const json = (res: import("node:http").ServerResponse, status: number, body: unknown) => {
    res.writeHead(status, { "content-type": "application/json" });
    res.end(JSON.stringify(body));
  };
  const span = (attribution: Record<string, string>) => (c: CallInfo) =>
    void exportSpan({ service: SERVER_INFO.name, ...c, attribution });
  const server = await startHttp({
    serve: (ctx) => createMcpServer(SERVER_INFO, tools, ctx, span(ctx.attribution)),
    authenticate: tokenIdentities(o.tokens),
    ...(o.host ? { host: o.host } : {}),
    port: o.port ?? 0,
    ...(o.allowedHosts ? { allowedHosts: o.allowedHosts } : {}),
    routes: {
      "/_audit": (who, res) =>
        who === admin
          ? json(res, 200, { records: store.audit, dropped: store.auditDropped })
          : json(res, 403, { error: "admin only" }),
      // the gateway's write log beside the MCP endpoint, for any authenticated caller (M16b b1, b3)
      "/mcp/_writes": (_who, res) =>
        json(res, 200, { writes: store.writes, dropped: store.writesDropped }),
      "/_state": (who, res) =>
        who === admin
          ? json(res, 200, { issues: store.issues })
          : json(res, 403, { error: "admin only" }),
    },
  });
  return Object.assign(server, { store });
}
