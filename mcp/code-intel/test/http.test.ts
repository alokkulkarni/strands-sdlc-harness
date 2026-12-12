// The streamable HTTP transport (SDD 08 §2: code-intel on 7410 for host IDEs): loopback by default, Host and Origin
// checked (DNS rebinding), a request size limit, a bearer token when bound beyond loopback, /healthz for compose.
import { spawnSync } from "node:child_process";
import { request } from "node:http";
import { PassThrough } from "node:stream";
import { join, resolve } from "node:path";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { StreamableHTTPClientTransport } from "@modelcontextprotocol/sdk/client/streamableHttp.js";
import { afterEach, beforeAll, describe, expect, it } from "vitest";
import { extract } from "../src/pipeline.js";
import { startHttp, type HttpServer } from "../src/server/http.js";
import { FIXTURES, scratch } from "./helpers.js";

let root = "";
const servers: HttpServer[] = [];
beforeAll(async () => {
  root = scratch(join(FIXTURES, "java"), { git: true });
  await extract(root);
});
afterEach(async () => {
  for (const s of servers.splice(0)) await s.close();
});
const start = async (o: Parameters<typeof startHttp>[0]): Promise<HttpServer> => {
  const s = await startHttp(o);
  servers.push(s);
  return s;
};

/** A raw request, so Host and Origin can be set (fetch forbids both). */
function raw(
  port: number,
  o: { method?: string; path?: string; headers?: Record<string, string>; body?: string },
): Promise<{ status: number; body: string }> {
  return new Promise((done, fail) => {
    const req = request(
      {
        host: "127.0.0.1",
        port,
        method: o.method ?? "POST",
        path: o.path ?? "/mcp",
        headers: o.headers ?? {},
      },
      (res) => {
        let body = "";
        res.on("data", (c: Buffer) => (body += c.toString()));
        res.on("end", () => done({ status: res.statusCode ?? 0, body }));
      },
    );
    req.on("error", fail);
    req.end(o.body ?? "");
  });
}

const init = JSON.stringify({
  jsonrpc: "2.0",
  id: 1,
  method: "initialize",
  params: {
    protocolVersion: "2025-06-18",
    capabilities: {},
    clientInfo: { name: "t", version: "0" },
  },
});
const mcpHeaders = (port: number, extra: Record<string, string> = {}): Record<string, string> => ({
  host: `127.0.0.1:${port}`,
  "content-type": "application/json",
  accept: "application/json, text/event-stream",
  ...extra,
});

describe("code-intel over streamable HTTP", () => {
  it("binds to 127.0.0.1 and answers MCP calls; /healthz for compose", async () => {
    const s = await start({ root, port: 0 });
    expect(s.host).toBe("127.0.0.1");
    expect((await raw(s.port, { method: "GET", path: "/healthz" })).body).toBe("ok\n");
    const client = new Client({ name: "t", version: "0" });
    await client.connect(
      new StreamableHTTPClientTransport(new URL(`http://127.0.0.1:${s.port}/mcp`)),
    );
    expect((await client.listTools()).tools).toHaveLength(15);
    const r = (await client.callTool({ name: "endpoints", arguments: {} })) as {
      content: { text: string }[];
    };
    expect(
      JSON.parse(r.content[0]?.text ?? "{}").results.map((e: { name: string }) => e.name),
    ).toEqual(["GET /orders/{id}", "POST /orders"]);
    await client.close();
  });

  it("refuses a foreign Host or Origin (DNS rebinding), other methods and paths", async () => {
    const s = await start({ root, port: 0 });
    expect(
      (await raw(s.port, { headers: mcpHeaders(s.port, { host: "evil.example" }), body: init }))
        .status,
    ).toBe(403);
    expect(
      (
        await raw(s.port, {
          headers: mcpHeaders(s.port, { origin: "http://evil.example" }),
          body: init,
        })
      ).status,
    ).toBe(403);
    expect(
      (
        await raw(s.port, {
          headers: mcpHeaders(s.port, { origin: `http://localhost:${s.port}` }),
          body: init,
        })
      ).status,
    ).toBe(200);
    expect((await raw(s.port, { method: "GET", headers: mcpHeaders(s.port) })).status).toBe(405);
    expect((await raw(s.port, { method: "DELETE", headers: mcpHeaders(s.port) })).status).toBe(405);
    expect(
      (await raw(s.port, { path: "/other", headers: mcpHeaders(s.port), body: init })).status,
    ).toBe(404);
    expect((await raw(s.port, { headers: mcpHeaders(s.port), body: "{not json" })).status).toBe(
      400,
    );
  });

  it("refuses JSON-RPC batches, chunked bodies over the limit, and survives an aborted request", async () => {
    const s = await start({ root, port: 0, maxBodyBytes: 1024 });
    expect((await raw(s.port, { headers: mcpHeaders(s.port), body: `[${init}]` })).status).toBe(
      400,
    );
    const chunked = await new Promise<number>((done, fail) => {
      const req = request(
        {
          host: "127.0.0.1",
          port: s.port,
          method: "POST",
          path: "/mcp",
          headers: { ...mcpHeaders(s.port), "transfer-encoding": "chunked" },
        },
        (res) => {
          res.resume();
          done(res.statusCode ?? 0);
        },
      );
      req.on("error", fail);
      for (let i = 0; i < 4; i++) req.write("x".repeat(600));
      req.end();
    });
    expect(chunked).toBe(413);
    await new Promise<void>((done) => {
      const req = request({
        host: "127.0.0.1",
        port: s.port,
        method: "POST",
        path: "/mcp",
        headers: mcpHeaders(s.port),
      });
      req.on("error", () => done());
      req.write("{");
      setTimeout(() => {
        req.destroy();
        done();
      }, 50);
    });
    expect((await raw(s.port, { headers: mcpHeaders(s.port), body: init })).status).toBe(200);
  });

  it("refuses a request body over the size limit", async () => {
    const s = await start({ root, port: 0, maxBodyBytes: 1024 });
    const big = JSON.stringify({
      jsonrpc: "2.0",
      id: 1,
      method: "tools/list",
      params: { pad: "x".repeat(2000) },
    });
    expect((await raw(s.port, { headers: mcpHeaders(s.port), body: big })).status).toBe(413);
  });

  it("requires the bearer token when one is set, and always when bound beyond loopback", async () => {
    await expect(startHttp({ root, port: 0, host: "0.0.0.0" })).rejects.toThrow(
      /binding 0\.0\.0\.0 needs a token/,
    );
    const s = await start({
      root,
      port: 0,
      token: "local-test-token",
      allowedHosts: ["code-intel:7410"],
    });
    expect((await raw(s.port, { headers: mcpHeaders(s.port), body: init })).status).toBe(401);
    expect(
      (
        await raw(s.port, {
          headers: mcpHeaders(s.port, { authorization: "Bearer wrong" }),
          body: init,
        })
      ).status,
    ).toBe(401);
    // The scheme is case-insensitive (RFC 7235).
    expect(
      (
        await raw(s.port, {
          headers: mcpHeaders(s.port, { authorization: "bearer local-test-token" }),
          body: init,
        })
      ).status,
    ).toBe(200);
    const ok = { authorization: "Bearer local-test-token" };
    expect((await raw(s.port, { headers: mcpHeaders(s.port, ok), body: init })).status).toBe(200);
    expect(
      (
        await raw(s.port, {
          headers: mcpHeaders(s.port, { ...ok, host: "code-intel:7410" }),
          body: init,
        })
      ).status,
    ).toBe(200);
    expect((await raw(s.port, { method: "GET", path: "/healthz" })).status).toBe(200);
  });
});

describe("the harness-code-intel-mcp bin", () => {
  const bin = resolve(import.meta.dirname, "../dist/bin.js");
  it("refuses to bind beyond loopback without a token, and unknown options (exit 2)", () => {
    const wide = spawnSync(process.execPath, [bin, "--http", "--host", "0.0.0.0", "--port", "0"], {
      cwd: root,
      encoding: "utf8",
      env: { ...process.env, HARNESS_CODE_INTEL_TOKEN: "" },
    });
    expect(wide.status).toBe(2);
    expect(wide.stderr).toMatch(/binding 0\.0\.0\.0 needs a token/);
    const bad = spawnSync(process.execPath, [bin, "--nope"], { cwd: root, encoding: "utf8" });
    expect(bad.status).toBe(2);
    expect(bad.stderr).toMatch(/unknown option --nope/);
  });
});

describe("the command line (in process)", () => {
  it("parses options and serves HTTP with the token from the named variable", async () => {
    const { main, parseArgs } = await import("../src/server/main.js");
    expect(
      parseArgs(
        [
          "--http",
          "--host",
          "::1",
          "--port",
          "7410",
          "--allowed-hosts",
          "a:1,b:2",
          "--root",
          "/r",
          "--token-env",
          "T",
        ],
        "/c",
      ),
    ).toEqual({
      http: true,
      host: "::1",
      port: 7410,
      allowedHosts: ["a:1", "b:2"],
      root: "/r",
      tokenEnv: "T",
    });
    expect(() => parseArgs(["--port"], "/c")).toThrow("--port needs a value");
    expect(() => parseArgs(["--port", "x"], "/c")).toThrow("--port must be 0–65535");
    const lines: string[] = [];
    const s = await main(
      ["--http", "--port", "0", "--host", "0.0.0.0"],
      { HARNESS_CODE_INTEL_TOKEN: "t0ken" },
      root,
      (l) => lines.push(l),
    );
    if (!s) throw new Error("no server");
    servers.push(s);
    expect(lines[0]).toMatch(
      /^harness-code-intel-mcp: serving http:\/\/0\.0\.0\.0:\d+\/mcp \(read-only\)$/,
    );
    expect(
      (
        await raw(s.port, {
          headers: mcpHeaders(s.port, { authorization: "Bearer t0ken" }),
          body: init,
        })
      ).status,
    ).toBe(200);
  });
});

describe("stdio (in process)", () => {
  it("serves MCP over the given streams", async () => {
    const { main } = await import("../src/server/main.js");
    const input = new PassThrough();
    const output = new PassThrough();
    let out = "";
    output.on("data", (c: Buffer) => (out += c.toString()));
    expect(
      await main(["--root", root], {}, "/", () => undefined, { stdin: input, stdout: output }),
    ).toBeUndefined();
    input.write(`${init}\n`);
    input.write(`${JSON.stringify({ jsonrpc: "2.0", method: "notifications/initialized" })}\n`);
    input.write(`${JSON.stringify({ jsonrpc: "2.0", id: 2, method: "tools/list" })}\n`);
    await new Promise((done) => setTimeout(done, 300));
    const lines = out
      .trim()
      .split("\n")
      .map((l) => JSON.parse(l) as { id: number; result: { tools?: unknown[] } });
    expect(lines.find((l) => l.id === 2)?.result.tools).toHaveLength(15);
    input.end();
  });
});
