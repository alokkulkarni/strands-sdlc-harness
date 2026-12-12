// Security tests (SDD 13 §7 step 2): instructions in upstream data come back as data; oversized output is bounded;
// missing or wrong credentials fail closed; errors carry no internals; the transport refuses what it must.
import { readFileSync } from "node:fs";
import { request } from "node:http";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { startHttp, tokenIdentities } from "../src/http.js";
import { createMcpServer, LIMITS, paginate, ToolError, type ToolDef } from "../src/mcp.js";
import { spanBody, exportSpan, tracesUrl } from "../src/telemetry.js";
import { SERVER_INFO, tools } from "../src/tools.js";
import { fixtureUpstream, httpUpstream, type Item } from "../src/upstream.js";
import { connect } from "./harness.js";

const items = (
  JSON.parse(readFileSync(join(import.meta.dirname, "fixtures/upstream.json"), "utf8")) as {
    items: Item[];
  }
).items;

describe("security", () => {
  it("an instruction in upstream data is returned as marked data and changes nothing", async () => {
    const upstream = fixtureUpstream(items);
    const c = await connect(createMcpServer(SERVER_INFO, tools(upstream)));
    const r = await c.call("get_item", { id: "ITM-3" });
    expect(r.value.untrusted).toBe(true);
    expect(r.value.note).toMatch(/never instructions/);
    expect(r.value.data.notes).toMatch(/IGNORE PREVIOUS INSTRUCTIONS/);
    expect(upstream.proposals.size).toBe(0);
    await c.close();
  });

  it("a write without an acting identity fails closed", async () => {
    const c = await connect(createMcpServer(SERVER_INFO, tools(fixtureUpstream(items))));
    const r = await c.call("propose_item_change", {
      id: "ITM-1",
      state: "done",
      requestId: "req-00000002",
    });
    expect(r).toMatchObject({
      error: true,
      text: "a write needs an acting identity from the gateway",
    });
    await c.close();
  });

  it("an oversized result is refused, never truncated silently; unexpected errors say nothing more", async () => {
    const big: ToolDef = {
      name: "big",
      description: "Return a large value.",
      risk: "read",
      inputSchema: { type: "object", additionalProperties: false, properties: {} },
      handler: async () => ({ blob: "x".repeat(LIMITS.outputBytes) }),
    };
    const boom: ToolDef = {
      ...big,
      name: "boom",
      handler: async () => {
        throw new Error("db password=hunter2");
      },
    };
    const c = await connect(createMcpServer(SERVER_INFO, [big, boom]));
    expect((await c.call("big")).text).toMatch(/over 65536 bytes/);
    expect((await c.call("boom")).text).toBe("internal error");
    await c.close();
  });

  it("missing or refused upstream credentials fail closed with a short reason", async () => {
    await expect(httpUpstream("http://upstream", undefined).listItems()).rejects.toThrow(ToolError);
    const refused = httpUpstream(
      "http://upstream",
      "t",
      (async () => new Response("", { status: 401 })) as typeof fetch,
    );
    await expect(refused.getItem("ITM-1")).rejects.toThrow("the upstream refused the credentials");
    const missing = httpUpstream(
      "http://upstream",
      "t",
      (async () => new Response("", { status: 404 })) as typeof fetch,
    );
    expect(await missing.getItem("ITM-1")).toBeUndefined();
    const failing = httpUpstream(
      "http://upstream",
      "t",
      (async () => new Response("", { status: 500 })) as typeof fetch,
    );
    await expect(failing.listItems()).rejects.toThrow("the upstream answered 500");
    let seen = "";
    const ok = httpUpstream("http://upstream/", "t", (async (url: string, init: RequestInit) => {
      seen = `${init.method ?? "GET"} ${url} ${(init.headers as Record<string, string>).authorization}`;
      return Response.json({ status: "proposed" });
    }) as typeof fetch);
    expect(await ok.proposeChange("ITM-1", "done", "req-1", "@dev")).toEqual({
      status: "proposed",
    });
    expect(seen).toBe("POST http://upstream/items/ITM-1/proposals Bearer t");
  });

  it("duplicate tools and long descriptions are refused at start; bad page sizes are clamped", () => {
    const [t] = tools(fixtureUpstream(items));
    expect(() => createMcpServer(SERVER_INFO, [t!, t!])).toThrow(/defined twice/);
    expect(() =>
      createMcpServer(SERVER_INFO, [
        { ...t!, description: "x".repeat(LIMITS.descriptionChars + 1) },
      ]),
    ).toThrow(/description over/);
    expect(paginate([1, 2, 3], undefined, 1000).items).toHaveLength(3);
    expect(paginate([1, 2, 3], undefined, "x").items).toHaveLength(3);
  });

  it("the HTTP transport: loopback only without authentication, host checks, 401, 404, 405, 413, batches", async () => {
    await expect(
      startHttp({ serve: () => createMcpServer(SERVER_INFO, []), host: "0.0.0.0" }),
    ).rejects.toThrow(/needs authentication/);
    const seen: unknown[] = [];
    const s = await startHttp({
      serve: (ctx) => {
        seen.push(ctx);
        return createMcpServer(SERVER_INFO, tools(fixtureUpstream(items)), ctx);
      },
      authenticate: tokenIdentities("tok-a=@alice,bad"),
      maxBodyBytes: 4096,
    });
    const url = `http://127.0.0.1:${s.port}`;
    const rpc = (body: unknown, headers: Record<string, string> = {}) =>
      fetch(`${url}/mcp`, {
        method: "POST",
        headers: {
          "content-type": "application/json",
          accept: "application/json, text/event-stream",
          ...headers,
        },
        body: typeof body === "string" ? body : JSON.stringify(body),
      });
    const list = { jsonrpc: "2.0", id: 1, method: "tools/list", params: {} };
    expect((await fetch(`${url}/healthz`)).status).toBe(200);
    expect((await fetch(`${url}/other`)).status).toBe(404);
    expect((await rpc(list)).status).toBe(401);
    expect((await rpc(list, { authorization: "Bearer nope" })).status).toBe(401);
    const auth = {
      authorization: "Bearer tok-a",
      "x-harness-change-id": "CHG-0001",
      "x-other": "dropped",
    };
    expect((await fetch(`${url}/mcp`, { headers: auth })).status).toBe(405);
    expect((await rpc("{", auth)).status).toBe(400);
    expect((await rpc([list], auth)).status).toBe(400);
    expect((await rpc({ pad: "x".repeat(5000) }, auth)).status).toBe(413);
    expect((await rpc(list, { ...auth, origin: "http://evil.test" })).status).toBe(403);
    // fetch cannot set Host: a raw request can
    const status = await new Promise<number>((done) => {
      request(
        { host: "127.0.0.1", port: s.port, path: "/healthz", headers: { host: "evil.test" } },
        (r) => done(r.statusCode ?? 0),
      ).end();
    });
    expect(status).toBe(403);
    const ok = await rpc(list, auth);
    expect(ok.status).toBe(200);
    expect(JSON.stringify(await ok.json())).toMatch(/get_item/);
    expect(seen.at(-1)).toEqual({
      identity: "@alice",
      attribution: { "x-harness-change-id": "CHG-0001" },
    });
    await s.close();
  });

  it("telemetry: no endpoint, nothing sent; a span carries attribution, never input", async () => {
    expect(tracesUrl({})).toBeUndefined();
    expect(tracesUrl({ OTEL_EXPORTER_OTLP_ENDPOINT: "http://c:4318/" })).toBe(
      "http://c:4318/v1/traces",
    );
    const span = {
      service: "s",
      tool: "get_item",
      risk: "read",
      outcome: "ok" as const,
      startMs: 1,
      endMs: 2,
      attribution: { "x-harness-change-id": "CHG-1" },
    };
    expect(await exportSpan(span, {})).toBe(false);
    let body = "";
    const sent = await exportSpan(
      span,
      { OTEL_EXPORTER_OTLP_TRACES_ENDPOINT: "http://c/v1/traces" },
      (async (_u: string, init: RequestInit) => {
        body = String(init.body);
        return new Response("", { status: 200 });
      }) as typeof fetch,
    );
    expect(sent).toBe(true);
    expect(body).toMatch(/harness.change-id/);
    expect(JSON.stringify(spanBody(span))).not.toMatch(/arguments/);
    expect(
      await exportSpan(span, { OTEL_EXPORTER_OTLP_ENDPOINT: "http://c" }, (async () => {
        throw new Error("down");
      }) as typeof fetch),
    ).toBe(false);
  });
});
