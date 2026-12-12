import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, symlinkSync, writeFileSync } from "node:fs";
import {
  createServer as createHttp,
  type IncomingHttpHeaders,
  type Server as HttpServer,
} from "node:http";
import type { AddressInfo } from "node:net";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { InMemoryTransport } from "@modelcontextprotocol/sdk/inMemory.js";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { configFromEnv, createServer, TOOLS } from "../src/index.js";

// M06 test 3 (REQ-MDL-006, REQ-MDL-003; SDD 04 §5, SDD 13 §2 and §4): the model-tasks MCP server, tested with the MCP
// SDK client against a fake gateway. Inputs are read from repo paths; outputs are validated; every call goes to the
// gateway with the session's key and the run's tags; budget, rate-limit and auth refusals are clear tool errors.
const REPO = resolve(import.meta.dirname, "../../..");

interface Seen {
  path: string;
  headers: IncomingHttpHeaders;
  body: any;
}
let gateway: HttpServer;
let url = "";
let seen: Seen[] = [];
let replies: { status: number; body: unknown; headers?: Record<string, string> }[] = [];
let root = "";
let sleeps: number[] = [];
let logs: string[] = [];

const reply = (status: number, content: string | object) =>
  replies.push({
    status,
    body:
      status === 200
        ? {
            choices: [
              {
                message: {
                  content: typeof content === "string" ? content : JSON.stringify(content),
                },
              },
            ],
          }
        : { error: { message: typeof content === "string" ? content : JSON.stringify(content) } },
  });

beforeEach(async () => {
  seen = [];
  replies = [];
  sleeps = [];
  logs = [];
  root = mkdtempSync(join(tmpdir(), "model-tasks-"));
  mkdirSync(join(root, "src"));
  writeFileSync(join(root, "src/a.ts"), "export const a = 1;\n");
  writeFileSync(join(root, "src/b.ts"), "export const b = 2;\n");
  gateway = createHttp((req, res) => {
    let raw = "";
    req.on("data", (c) => (raw += c));
    req.on("end", () => {
      seen.push({ path: req.url ?? "", headers: req.headers, body: JSON.parse(raw || "{}") });
      const r = replies.shift() ?? { status: 500, body: { error: { message: "no reply queued" } } };
      res
        .writeHead(r.status, { "content-type": "application/json", ...(r.headers ?? {}) })
        .end(JSON.stringify(r.body));
    });
  });
  await new Promise<void>((ok) => gateway.listen(0, "127.0.0.1", ok));
  url = `http://127.0.0.1:${(gateway.address() as AddressInfo).port}`;
});
afterEach(async () => {
  await new Promise((ok) => gateway.close(ok));
  rmSync(root, { recursive: true, force: true });
});

async function connect(env: Record<string, string> = {}): Promise<Client> {
  const cfg = configFromEnv(
    {
      GATEWAY_URL: url,
      GATEWAY_KEY: "sk-session",
      HARNESS_CHANGE_ID: "CHG-0007",
      HARNESS_SQUAD_SESSION_ID: "SQS-default-01J",
      HARNESS_RUN_AGENT: "sdlc-core:orchestrator",
      HARNESS_SQUAD: "default",
      HARNESS_PLATFORM: "payments",
      ...env,
    },
    root,
  );
  const server = createServer({
    ...cfg,
    sleep: async (ms) => void sleeps.push(ms),
    log: (line) => void logs.push(line),
  });
  const [a, b] = InMemoryTransport.createLinkedPair();
  const client = new Client({ name: "test", version: "0" });
  await Promise.all([server.connect(a), client.connect(b)]);
  return client;
}
const call = async (client: Client, name: string, args: Record<string, unknown>) =>
  (await client.callTool({ name, arguments: args })) as {
    isError?: boolean;
    content: { type: string; text: string }[];
  };
const text = (r: { content: { text: string }[] }) => r.content.map((c) => c.text).join("");

describe("model-tasks MCP server (M06 test 3)", () => {
  it("lists exactly the tools of the governed snapshot (governance/mcp-tools/model-tasks.json)", async () => {
    const snapshot = JSON.parse(
      readFileSync(join(REPO, "governance/mcp-tools/model-tasks.json"), "utf8"),
    );
    expect(TOOLS).toEqual(snapshot.tools);
    const listed = await (await connect()).listTools();
    expect(
      listed.tools.map((t) => ({
        name: t.name,
        description: t.description,
        inputSchema: t.inputSchema,
      })),
    ).toEqual(snapshot.tools);
  });

  it("no tool schema has a top-level anyOf, oneOf or allOf: the Anthropic API refuses them (M06c end-to-end check)", () => {
    for (const t of TOOLS)
      for (const k of ["anyOf", "oneOf", "allOf"])
        expect(t.inputSchema, t.name).not.toHaveProperty(k);
  });

  it("summarise and extract_structured need paths or text, and call nothing without", async () => {
    const client = await connect();
    expect(text(await call(client, "summarise", {}))).toMatch(/paths or text/);
    expect(text(await call(client, "extract_structured", { schema: { type: "object" } }))).toMatch(
      /paths or text/,
    );
    expect(seen).toEqual([]);
  });

  it("summarise reads repo paths and calls the gateway with the alias, the session key and the run's tags", async () => {
    reply(200, "a and b are constants (src/a.ts:1, src/b.ts:1)");
    const r = await call(await connect(), "summarise", {
      paths: ["src/a.ts", "src/b.ts"],
      maxWords: 50,
    });
    expect(r.isError).toBeFalsy();
    expect(text(r)).toContain("src/a.ts:1");
    const [req] = seen;
    expect(req!.path).toBe("/v1/chat/completions");
    expect(req!.headers.authorization).toBe("Bearer sk-session");
    expect(req!.headers["x-litellm-tags"]).toBe(
      "platform:payments,squad:default,change:payments/CHG-0007,session:SQS-default-01J,agent:sdlc-core:orchestrator",
    );
    expect(req!.headers["x-harness-run-agent"]).toBe("sdlc-core:orchestrator");
    expect(req!.body.max_tokens).toBeGreaterThan(0);
    expect(req!.headers["x-harness-change-id"]).toBe("CHG-0007");
    expect(req!.headers["x-harness-squad-session-id"]).toBe("SQS-default-01J");
    expect(req!.body.model).toBe("tasks/bulk-summarise");
    const prompt = JSON.stringify(req!.body.messages);
    expect(prompt).toContain("export const a = 1;");
    expect(prompt).toContain("src/b.ts");
  });

  it("summarise asks for path:Lstart-Lend citations; a content-filter answer is a tool error, not a summary (M11c Q14)", async () => {
    reply(200, "a is a constant (src/a.ts:L1-L1)");
    await call(await connect(), "summarise", { paths: ["src/a.ts"] });
    const system = String(seen[0]!.body.messages[0].content);
    expect(system).toContain("path:Lstart-Lend");
    expect(system).toContain("never a bare line range");
    reply(200, " - The generated text has been blocked by our content filters.");
    const r = await call(await connect(), "summarise", { text: "x" });
    expect(r.isError).toBe(true);
    expect(text(r)).toMatch(/^the model refused to answer \(content filter\)/);
  });

  it("refuses paths outside the repo, through a symlink, or missing, and calls nothing", async () => {
    const outside = mkdtempSync(join(tmpdir(), "outside-"));
    writeFileSync(join(outside, "secret.txt"), "s3cret");
    symlinkSync(outside, join(root, "link"));
    const client = await connect();
    for (const p of ["../x.ts", join(outside, "secret.txt"), "link/secret.txt", "src/missing.ts"]) {
      const r = await call(client, "summarise", { paths: [p] });
      expect(r.isError, p).toBe(true);
    }
    expect(seen).toEqual([]);
    rmSync(outside, { recursive: true, force: true });
  });

  it("classify answers by index (no echo of the items), validated for label, order and count", async () => {
    reply(200, [
      { index: 0, label: "billing", confidence: 0.9 },
      { index: 1, label: "auth", confidence: 0.8 },
    ]);
    const client = await connect();
    const ok = await call(client, "classify", {
      items: ["pay invoice", "reset password"],
      labels: ["billing", "auth"],
    });
    expect(ok.isError).toBeFalsy();
    expect(JSON.parse(text(ok))).toEqual([
      { index: 0, item: "pay invoice", label: "billing", confidence: 0.9 },
      { index: 1, item: "reset password", label: "auth", confidence: 0.8 },
    ]);
    expect(seen[0]!.body.model).toBe("tasks/classify");
    reply(200, [{ index: 0, label: "unknown", confidence: 0.5 }]);
    reply(200, [{ index: 0, label: "unknown", confidence: 0.5 }]);
    expect(
      (await call(client, "classify", { items: ["x"], labels: ["billing", "auth"] })).isError,
    ).toBe(true);
    reply(200, [
      { index: 1, label: "auth", confidence: 0.5 },
      { index: 0, label: "auth", confidence: 0.5 },
    ]);
    reply(200, [
      { index: 0, label: "auth", confidence: 0.5 },
      { index: 1, label: "billing", confidence: 0.5 },
    ]);
    const retried = await call(client, "classify", {
      items: ["x", "y"],
      labels: ["billing", "auth"],
    });
    expect(retried.isError).toBeFalsy();
    expect(JSON.parse(text(retried))[1].label).toBe("billing");
    // the answer's size follows the batch, under the output cap
    expect(seen.at(-1)!.body.max_tokens).toBe(260);
  });

  it("extract_structured validates the output against the schema, retries once with the errors, then refuses", async () => {
    const schema = {
      type: "object",
      required: ["name"],
      properties: { name: { type: "string" } },
      additionalProperties: false,
    };
    const client = await connect();
    reply(200, "not json");
    reply(200, '```json\n{"name": "Accounts"}\n```');
    const ok = await call(client, "extract_structured", {
      text: "Squad Accounts owns statements.",
      schema,
    });
    expect(ok.isError).toBeFalsy();
    expect(JSON.parse(text(ok))).toEqual({ name: "Accounts" });
    expect(seen).toHaveLength(2);
    expect(JSON.stringify(seen[1]!.body.messages)).toMatch(/did not match the schema/);
    expect(seen[0]!.body.model).toBe("tasks/extract");
    reply(200, { name: 3 });
    reply(200, { name: 4 });
    expect((await call(client, "extract_structured", { text: "x", schema })).isError).toBe(true);
  });

  it("compare lists differences between two sources", async () => {
    reply(200, { differences: [{ point: "value", detail: "a is 1, b is 2" }] });
    const r = await call(await connect(), "compare", {
      a: { path: "src/a.ts" },
      b: { path: "src/b.ts" },
      rubric: "exported values",
    });
    expect(r.isError).toBeFalsy();
    expect(JSON.parse(text(r)).differences).toHaveLength(1);
  });

  it("maps the gateway's refusals: budget (no retry, paused-budget), rate limit (backoff), key and model", async () => {
    const client = await connect();
    reply(422, { type: "budget_exceeded", message: "Budget has been exceeded" });
    const budget = await call(client, "summarise", { text: "x" });
    expect(budget.isError).toBe(true);
    expect(text(budget)).toMatch(/budget.*paused-budget/i);
    expect(seen).toHaveLength(1);
    seen = [];
    reply(429, "rate limited");
    reply(200, "ok");
    expect((await call(client, "summarise", { text: "x" })).isError).toBeFalsy();
    expect(seen).toHaveLength(2);
    seen = [];
    for (let i = 0; i < 4; i++) reply(429, "rate limited");
    const limited = await call(client, "summarise", { text: "x" });
    expect(limited.isError).toBe(true);
    expect(text(limited)).toMatch(/rate limit/i);
    expect(seen).toHaveLength(4);
    expect(sleeps.slice(-3).map((ms) => Math.floor(ms / 1000))).toEqual([1, 2, 4]);
    reply(401, "Key is blocked");
    expect(text(await call(client, "summarise", { text: "x" }))).toMatch(
      /gateway key.*Key is blocked/,
    );
    reply(403, "model not allowed");
    expect(text(await call(client, "summarise", { text: "x", alias: "tasks/classify" }))).toMatch(
      /tasks\/classify.*not allowed/,
    );
  });

  it("refuses an alias that is not a bounded-task alias, and input over the size bound", async () => {
    const client = await connect();
    expect(
      (await call(client, "summarise", { text: "x", alias: "harness/orchestrator" })).isError,
    ).toBe(true);
    writeFileSync(join(root, "big.txt"), "x".repeat(600_000));
    expect(text(await call(client, "summarise", { paths: ["big.txt"] }))).toMatch(/too large/);
    expect(seen).toEqual([]);
  });

  it("refuses to start without the gateway: it never calls a provider directly (registry localException, D-29)", () => {
    expect(() => configFromEnv({ GATEWAY_KEY: "k" }, root)).toThrow(/GATEWAY_URL/);
    expect(() => configFromEnv({ GATEWAY_URL: url }, root)).toThrow(/GATEWAY_KEY/);
    const cfg = configFromEnv({ GATEWAY_URL: url, GATEWAY_KEY: "k" }, root);
    expect(cfg.tags).toBe("");
  });

  it("refuses secrets files inside the repo, directly or through an in-repo symlink, and calls nothing", async () => {
    writeFileSync(join(root, ".env"), "TOKEN=x");
    mkdirSync(join(root, "certs"));
    writeFileSync(join(root, "certs/server.pem"), "-----BEGIN-----");
    mkdirSync(join(root, ".git"));
    writeFileSync(join(root, ".git/config"), "[core]");
    symlinkSync(join(root, ".env"), join(root, "src/settings.txt"));
    const client = await connect();
    writeFileSync(join(root, ".envrc"), "export TOKEN=x");
    writeFileSync(join(root, "infra.tfstate"), "{}");
    for (const p of [
      ".env",
      ".ENV",
      ".envrc",
      "certs/server.pem",
      "certs/SERVER.PEM",
      ".git/config",
      ".GIT/config",
      "infra.tfstate",
      "src/settings.txt",
      ".harness/x.json",
    ]) {
      const r = await call(client, "summarise", { paths: [p] });
      expect(r.isError, p).toBe(true);
    }
    expect(text(await call(client, "summarise", { paths: [".env"] }))).toMatch(/secrets/);
    expect(seen).toEqual([]);
  });

  it("checks size before reading, across all the files of a call, and refuses directories", async () => {
    writeFileSync(join(root, "half1.txt"), "x".repeat(300_000));
    writeFileSync(join(root, "half2.txt"), "x".repeat(300_000));
    const client = await connect();
    expect(text(await call(client, "summarise", { paths: ["half1.txt", "half2.txt"] }))).toMatch(
      /too large/,
    );
    expect(text(await call(client, "summarise", { paths: ["src"] }))).toMatch(/not a file/);
    expect(seen).toEqual([]);
  });

  it("compiles each caller schema on its own: the same $id twice works, an oversized or broken schema is refused", async () => {
    const client = await connect();
    const schema = { $id: "https://example.test/squad", type: "object", required: ["name"] };
    for (let i = 0; i < 2; i++) {
      reply(200, { name: "Accounts" });
      expect(
        (await call(client, "extract_structured", { text: "Accounts", schema })).isError,
        `call ${i}`,
      ).toBeFalsy();
    }
    const huge = { type: "object", description: "x".repeat(40_000) };
    expect(text(await call(client, "extract_structured", { text: "x", schema: huge }))).toMatch(
      /schema is too large/,
    );
    expect(
      text(await call(client, "extract_structured", { text: "x", schema: { type: "nope" } })),
    ).toMatch(/schema is not valid/);
  });

  it("retries 5xx like 429 and honours Retry-After; reports an unreachable gateway, a non-JSON body, an empty answer and 400", async () => {
    const client = await connect();
    replies.push({ status: 503, body: { error: { message: "busy" } } });
    reply(200, "ok");
    expect((await call(client, "summarise", { text: "x" })).isError).toBeFalsy();
    replies.push({
      status: 429,
      body: { error: { message: "slow down" } },
      headers: { "retry-after": "7" },
    });
    reply(200, "ok");
    expect((await call(client, "summarise", { text: "x" })).isError).toBeFalsy();
    expect(sleeps.at(-1)).toBe(7000);
    replies.push({ status: 200, body: { choices: [{ message: {} }] } });
    expect(text(await call(client, "summarise", { text: "x" }))).toMatch(/no text/);
    reply(400, "Invalid model name");
    expect(text(await call(client, "summarise", { text: "x" }))).toMatch(/killed or unknown/);
    const down = await connect({ GATEWAY_URL: "http://127.0.0.1:9" });
    expect(text(await call(down, "summarise", { text: "x" }))).toMatch(/unreachable/);
    const hung = createHttp(() => {});
    await new Promise<void>((ok) => hung.listen(0, "127.0.0.1", ok));
    const cfg = configFromEnv(
      { GATEWAY_URL: `http://127.0.0.1:${(hung.address() as AddressInfo).port}`, GATEWAY_KEY: "k" },
      root,
    );
    const server = createServer({ ...cfg, timeoutMs: 200, log: () => {} });
    const [ta, tb] = InMemoryTransport.createLinkedPair();
    const slow = new Client({ name: "test", version: "0" });
    await Promise.all([server.connect(ta), slow.connect(tb)]);
    expect(text(await call(slow, "summarise", { text: "x" }))).toMatch(/did not answer within/);
    hung.closeAllConnections();
    await new Promise((ok) => hung.close(ok));
  });

  it("parses JSON before falling back to a fence, compares text sources, and refuses a bad compare path", async () => {
    const client = await connect();
    reply(200, '{"differences": [{"point": "fence", "detail": "has ``` inside"}]}');
    const r = await call(client, "compare", {
      a: { text: "1" },
      b: { text: "2" },
      rubric: "values",
    });
    expect(JSON.parse(text(r)).differences[0].detail).toContain("```");
    expect(
      (await call(client, "compare", { a: { path: "../x" }, b: { text: "2" }, rubric: "r" }))
        .isError,
    ).toBe(true);
  });

  it("an empty text counts as no input; an internal error is a tool error, not a protocol failure", async () => {
    const client = await connect();
    expect(text(await call(client, "summarise", { text: "" }))).toMatch(/paths or text/);
    rmSync(root, { recursive: true, force: true });
    const r = await call(client, "summarise", { paths: ["src/a.ts"] });
    expect(r.isError).toBe(true);
    mkdirSync(root);
  });

  it("logs one line per call (tool, alias, status, bytes) on stderr for the operator", async () => {
    reply(200, "ok");
    await call(await connect(), "summarise", { text: "hello" });
    expect(logs).toHaveLength(1);
    expect(JSON.parse(logs[0]!)).toMatchObject({
      tool: "summarise",
      alias: "tasks/bulk-summarise",
      ok: true,
      bytes: 5,
    });
  });

  it("the registry records the snapshot's hash (core checks hashes only once an entry is approved)", () => {
    const registry = readFileSync(join(REPO, "governance/mcp-registry.yaml"), "utf8");
    const file = readFileSync(join(REPO, "governance/mcp-tools/model-tasks.json"));
    const hash = createHash("sha256").update(file).digest("hex");
    expect(registry).toContain(`definitionsHash: sha256:${hash}`);
  });

  it("the bin refuses to start without the gateway (exit 2)", () => {
    const bin = resolve(import.meta.dirname, "../dist/bin.js");
    const r = spawnSync(process.execPath, [bin], {
      env: { PATH: process.env.PATH },
      encoding: "utf8",
    });
    expect(r.status).toBe(2);
    expect(r.stderr).toMatch(/GATEWAY_URL is not set/);
  });

  it("configFromEnv sends harness run's own gateway tags when it exported them (DEV-093)", () => {
    expect(
      configFromEnv(
        {
          GATEWAY_URL: url,
          GATEWAY_KEY: "k",
          HARNESS_CHANGE_ID: "CHG-1",
          HARNESS_GATEWAY_TAGS: "squad:cards,change.id:CHG-1,jira.key:CARDS-2",
        },
        root,
      ).tags,
    ).toBe("squad:cards,change.id:CHG-1,jira.key:CARDS-2");
  });

  it("configFromEnv tags only what the environment carries", () => {
    expect(
      configFromEnv({ GATEWAY_URL: url, GATEWAY_KEY: "k", HARNESS_CHANGE_ID: "CHG-1" }, root).tags,
    ).toBe("change:CHG-1");
    expect(
      configFromEnv(
        { GATEWAY_URL: url, GATEWAY_KEY: "k", HARNESS_SQUAD_SESSION_ID: "SQS-a-1" },
        root,
      ).tags,
    ).toBe("session:SQS-a-1");
  });
});
