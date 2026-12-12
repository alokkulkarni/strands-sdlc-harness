// Streamable HTTP for the template (SDD 13 §7): the transport a gateway-hosted server runs behind the gateway. Keep
// this file as the template ships it. Checked before the MCP transport sees a byte:
// - bound to 127.0.0.1 unless told otherwise; any other address needs `authenticate` (fail-closed at start);
// - the Host header must name an allowed host (DNS rebinding), and an Origin, when present, an allowed origin;
// - POST /mcp only, GET /healthz for health checks, anything else 404;
// - the body is capped (413), must be JSON (400) and one message (no batches); header and request timeouts are set;
// - `authenticate` maps the Authorization header to the acting identity (the gateway forwards it); none → 401;
// - attribution headers (`x-harness-*`) reach the tools as data, bounded; they never authorise anything.
import { createHash, timingSafeEqual } from "node:crypto";
import {
  createServer as createHttpServer,
  type IncomingMessage,
  type ServerResponse,
} from "node:http";
import type { AddressInfo } from "node:net";
import type { Server } from "@modelcontextprotocol/sdk/server/index.js";
import { StreamableHTTPServerTransport } from "@modelcontextprotocol/sdk/server/streamableHttp.js";
import type { CallContext } from "./mcp.js";

export interface HttpOptions {
  /** A fresh MCP server for one request's context. */
  serve: (ctx: CallContext) => Server;
  host?: string;
  port?: number;
  /** Extra Host header values to accept, e.g. `mcp-example:7430` inside a compose network. */
  allowedHosts?: string[];
  allowedOrigins?: string[];
  /** The Authorization header → the acting identity, or undefined to refuse (401). Required beyond loopback. */
  authenticate?: (authorization: string | undefined) => string | undefined;
  maxBodyBytes?: number;
  /** Extra GET routes (an exact path → handler), e.g. metrics; they pass the Host check and `authenticate`. */
  routes?: Record<string, (identity: string | undefined, res: ServerResponse) => void>;
  /** Called once per answered MCP request (telemetry); never given the body. */
  onRequest?: (info: { status: number; ms: number; identity?: string }) => void;
}

export interface HttpServer {
  host: string;
  port: number;
  close(): Promise<void>;
}

const LOOPBACK = new Set(["127.0.0.1", "::1", "localhost"]);
export const MAX_BODY_BYTES = 256 * 1024;
const ATTRIBUTION = /^x-harness-[a-z0-9-]{1,40}$/;

function send(
  res: ServerResponse,
  status: number,
  body: string,
  headers: Record<string, string> = {},
): void {
  res.writeHead(status, { "content-type": "text/plain; charset=utf-8", ...headers });
  res.end(`${body}\n`);
}

/** The body, or undefined once it passes the cap (the answer is sent here). */
function readBody(
  req: IncomingMessage,
  res: ServerResponse,
  cap: number,
): Promise<string | undefined> {
  return new Promise((done) => {
    const chunks: Buffer[] = [];
    let size = 0;
    let settled = false;
    const finish = (v: string | undefined): void => {
      if (!settled) {
        settled = true;
        done(v);
      }
    };
    const onData = (c: Buffer): void => {
      size += c.length;
      if (size > cap) {
        req.off("data", onData);
        req.pause();
        res.once("finish", () => req.destroy());
        send(res, 413, `request body over ${cap} bytes`, { connection: "close" });
        finish(undefined);
        return;
      }
      chunks.push(c);
    };
    req.on("data", onData);
    req.on("end", () => finish(Buffer.concat(chunks).toString("utf8")));
    req.on("aborted", () => finish(undefined));
    req.on("error", () => finish(undefined));
    req.on("close", () => finish(undefined));
  });
}

/** `x-harness-*` headers, at most 16, values cut to 200 characters. */
export function attributionOf(headers: IncomingMessage["headers"]): Record<string, string> {
  const out: Record<string, string> = {};
  let n = 0;
  for (const [k, v] of Object.entries(headers)) {
    if (n >= 16) break;
    if (!ATTRIBUTION.test(k) || typeof v !== "string") continue;
    out[k] = v.slice(0, 200);
    n++;
  }
  return out;
}

const digest = (s: string): Buffer => createHash("sha256").update(s).digest();

/**
 * `token=identity,…` (the gateway's forwarded bearer tokens and whom each stands for) → an `authenticate` function
 * comparing in constant time per entry. Malformed pairs are skipped.
 */
export function tokenIdentities(
  spec: string | undefined,
): (authorization: string | undefined) => string | undefined {
  const entries = (spec ?? "")
    .split(",")
    .map((p) => p.split("="))
    .filter((p): p is [string, string] => p.length === 2 && p[0] !== "" && p[1] !== "")
    .map(([t, who]) => ({ token: digest(t), who }));
  return (authorization) => {
    const given = /^bearer (\S{1,512})$/i.exec(authorization ?? "")?.[1];
    if (!given) return undefined;
    const d = digest(given);
    return entries.find((e) => timingSafeEqual(e.token, d))?.who;
  };
}

export async function startHttp(o: HttpOptions): Promise<HttpServer> {
  const host = o.host ?? "127.0.0.1";
  if (!LOOPBACK.has(host) && !o.authenticate)
    throw new Error(`binding ${host} needs authentication: only loopback may serve without it`);
  const cap = o.maxBodyBytes ?? MAX_BODY_BYTES;
  let hosts = new Set<string>();
  let origins = new Set<string>();

  const handle = async (req: IncomingMessage, res: ServerResponse): Promise<void> => {
    const started = Date.now();
    const reqHost = (req.headers.host ?? "").toLowerCase();
    if (!hosts.has(reqHost)) return send(res, 403, "forbidden host");
    const path = (req.url ?? "/").split("?")[0];
    if (req.method === "GET" && path === "/healthz") return send(res, 200, "ok");
    const route =
      req.method === "GET" && path && o.routes && Object.hasOwn(o.routes, path)
        ? o.routes[path]
        : undefined;
    if (path !== "/mcp" && !route) return send(res, 404, "not found");
    let identity: string | undefined;
    if (o.authenticate) {
      identity = o.authenticate(req.headers.authorization);
      if (!identity) return send(res, 401, "unauthorized", { "www-authenticate": "Bearer" });
    }
    if (route) return route(identity, res);
    if (req.method !== "POST")
      return send(res, 405, "method not allowed: POST only", { allow: "POST" });
    const origin = req.headers.origin;
    if (origin !== undefined && !origins.has(origin.toLowerCase()))
      return send(res, 403, "forbidden origin");
    const raw = await readBody(req, res, cap);
    if (raw === undefined) return;
    let body: unknown;
    try {
      body = JSON.parse(raw);
    } catch {
      return send(res, 400, "body is not JSON");
    }
    if (Array.isArray(body)) return send(res, 400, "JSON-RPC batches are not accepted");
    const mcp = o.serve({
      ...(identity ? { identity } : {}),
      attribution: attributionOf(req.headers),
    });
    const transport = new StreamableHTTPServerTransport({
      sessionIdGenerator: undefined,
      enableJsonResponse: true,
    });
    res.on("close", () => {
      void transport.close();
      void mcp.close();
      o.onRequest?.({
        status: res.statusCode,
        ms: Date.now() - started,
        ...(identity ? { identity } : {}),
      });
    });
    await mcp.connect(transport);
    await transport.handleRequest(req, res, body);
  };
  const server = createHttpServer({ connectionsCheckingInterval: 2000 }, (req, res) => {
    handle(req, res).catch(() => {
      if (!res.headersSent) send(res, 500, "internal error");
      else res.destroy();
    });
  });
  server.maxConnections = 64;
  server.headersTimeout = 10_000;
  server.requestTimeout = 30_000;
  await new Promise<void>((done, fail) => {
    server.once("error", fail);
    server.listen(o.port ?? 0, host, () => done());
  });
  const port = (server.address() as AddressInfo).port;
  hosts = new Set(
    [`127.0.0.1:${port}`, `localhost:${port}`, `[::1]:${port}`, ...(o.allowedHosts ?? [])].map(
      (h) => h.toLowerCase(),
    ),
  );
  origins = new Set(
    [...[...hosts].map((h) => `http://${h}`), ...(o.allowedOrigins ?? [])].map((x) =>
      x.toLowerCase(),
    ),
  );
  return { host, port, close: () => new Promise<void>((done) => server.close(() => done())) };
}
