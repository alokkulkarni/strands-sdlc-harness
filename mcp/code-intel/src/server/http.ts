// code-intel over streamable HTTP (SDD 08 §2: port 7410 for host IDEs). Stateless: one server and transport per
// request. Checked before the MCP transport sees a byte (REQ-SEC-006):
// - bound to 127.0.0.1 unless told otherwise; any other address needs a bearer token (fail-closed at start);
// - the Host header must name an allowed host (DNS rebinding), and an Origin, when present, an allowed origin;
// - POST /mcp only (GET and DELETE 405), GET /healthz for the compose healthcheck, anything else 404;
// - the body is capped (413, chunked bodies too), must be JSON (400) and one message (no batches); header and request
//   timeouts are set, at most 64 connections; /healthz needs no token (it says only "ok": the compose healthcheck).
import { createHash, timingSafeEqual } from "node:crypto";
import {
  createServer as createHttpServer,
  type IncomingMessage,
  type ServerResponse,
} from "node:http";
import type { AddressInfo } from "node:net";
import { StreamableHTTPServerTransport } from "@modelcontextprotocol/sdk/server/streamableHttp.js";
import { createServer } from "./index.js";

export interface HttpOptions {
  root: string;
  host?: string;
  port?: number;
  /** Extra Host header values to accept, e.g. `code-intel:7410` inside the compose network. */
  allowedHosts?: string[];
  /** Extra Origin values to accept (browsers); http://<allowed host> is accepted already. */
  allowedOrigins?: string[];
  /** A bearer token; required when the host is not a loopback address. */
  token?: string;
  maxBodyBytes?: number;
}

export interface HttpServer {
  host: string;
  port: number;
  close(): Promise<void>;
}

const LOOPBACK = new Set(["127.0.0.1", "::1", "localhost"]);
export const MAX_BODY_BYTES = 256 * 1024;

const digest = (s: string): Buffer => createHash("sha256").update(s).digest();

function send(
  res: ServerResponse,
  status: number,
  text: string,
  headers: Record<string, string> = {},
): void {
  res.writeHead(status, { "content-type": "text/plain; charset=utf-8", ...headers });
  res.end(`${text}\n`);
}

/** The body, or undefined once it passes the cap (the response is sent here). */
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
        // Counted per chunk, so a chunked body (no Content-Length) is capped too. Stop reading, answer, then close
        // the connection once the answer is out.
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
    // A client that goes away mid-body: nothing to answer, nothing left waiting.
    req.on("aborted", () => finish(undefined));
    req.on("error", () => finish(undefined));
    req.on("close", () => finish(undefined));
  });
}

export async function startHttp(o: HttpOptions): Promise<HttpServer> {
  const host = o.host ?? "127.0.0.1";
  if (!LOOPBACK.has(host) && !o.token)
    throw new Error(
      `binding ${host} needs a token (HARNESS_CODE_INTEL_TOKEN): code-intel serves the repository's source`,
    );
  const cap = o.maxBodyBytes ?? MAX_BODY_BYTES;
  const token = o.token ? digest(o.token) : undefined;
  let hosts = new Set<string>();
  let origins = new Set<string>();

  const handle = async (req: IncomingMessage, res: ServerResponse): Promise<void> => {
    const reqHost = (req.headers.host ?? "").toLowerCase();
    if (!hosts.has(reqHost)) return send(res, 403, "forbidden host");
    const path = (req.url ?? "/").split("?")[0];
    if (req.method === "GET" && path === "/healthz") return send(res, 200, "ok");
    if (path !== "/mcp") return send(res, 404, "not found");
    if (token) {
      const auth = req.headers.authorization ?? "";
      const given = /^bearer (.+)$/i.exec(auth)?.[1]; // the scheme is case-insensitive (RFC 7235)
      if (!given || !timingSafeEqual(digest(given), token))
        return send(res, 401, "unauthorized", { "www-authenticate": "Bearer" });
    }
    if (req.method !== "POST")
      return send(res, 405, "method not allowed: POST only", { allow: "POST" });
    const origin = req.headers.origin;
    if (origin !== undefined && !origins.has(origin.toLowerCase()))
      return send(res, 403, "forbidden origin");
    const text = await readBody(req, res, cap);
    if (text === undefined) return;
    let body: unknown;
    try {
      body = JSON.parse(text);
    } catch {
      return send(res, 400, "body is not JSON");
    }
    // One message per request: MCP 2025-06-18 has no batches, and a batch would multiply one request's work.
    if (Array.isArray(body)) return send(res, 400, "JSON-RPC batches are not accepted");
    const mcp = createServer({ root: o.root });
    const transport = new StreamableHTTPServerTransport({
      sessionIdGenerator: undefined,
      enableJsonResponse: true,
    });
    res.on("close", () => {
      void transport.close();
      void mcp.close();
    });
    await mcp.connect(transport);
    await transport.handleRequest(req, res, body);
  };
  // Header and request timeouts are checked every 2 s (Node's default is 30 s, which would let the 10 s limit slip).
  const server = createHttpServer({ connectionsCheckingInterval: 2000 }, (req, res) => {
    // An unexpected failure answers 500 without detail and never takes the server down.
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
    server.listen(o.port ?? 7410, host, () => done());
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
  return {
    host,
    port,
    close: () => new Promise<void>((done) => server.close(() => done())),
  };
}
