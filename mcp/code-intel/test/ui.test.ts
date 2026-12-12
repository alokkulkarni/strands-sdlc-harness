// M11 test 6 (REQ-RE-005, SDD 05 §7): the web fixture's screens inventoried (routes, the components each renders, the
// APIs it calls, navigation, design tokens), captured from the running app, a screen-flow diagram, Figma frames as a
// test file (M08 decision 40: no use_figma grant) and an HTML catalogue that renders. screens.json is agent-writable,
// so capture and the catalogue read it as untrusted (rule e2): ids, routes and screenshots checked, text escaped.
import { createServer } from "node:http";
import { chmodSync, existsSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { extract } from "../src/pipeline.js";
import { uiCapture, uiCatalogue, uiInventory } from "../src/ui.js";
import { FIXTURES, REPO_FIXTURES, edges, jsonl, nodes, put, scratch } from "./helpers.js";

const read = (root: string, rel: string): string => readFileSync(join(root, rel), "utf8");
const PNG = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0, 0, 0, 0]);

/** A fake `playwright` CLI: records its arguments, writes a PNG (or text, to test the check) to its last one. */
function fakePlaywright(mode: "png" | "text" = "png"): { bin: string; calls: () => string[][] } {
  const dir = mkdtempSync(join(tmpdir(), "fake-playwright-"));
  const log = join(dir, "calls.jsonl");
  writeFileSync(log, "");
  const bin = join(dir, "playwright");
  writeFileSync(
    bin,
    `#!/usr/bin/env node
const fs = require("node:fs");
const a = process.argv.slice(2);
fs.appendFileSync(${JSON.stringify(log)}, JSON.stringify(a) + "\\n");
fs.writeFileSync(a[a.length - 1], ${mode === "png" ? `Buffer.from(${JSON.stringify([...PNG])})` : '"not a png"'});
`,
  );
  chmodSync(bin, 0o755);
  return {
    bin,
    calls: () =>
      readFileSync(log, "utf8")
        .split("\n")
        .filter(Boolean)
        .map((l) => JSON.parse(l) as string[]),
  };
}

describe("the UI in the code graph", () => {
  it("records RENDERS, routes as Screen nodes and NAVIGATES_TO", async () => {
    const d = scratch(join(FIXTURES, "ui"), { git: true });
    await extract(d);
    const rows = jsonl(d);
    expect(nodes(rows, "Screen")).toEqual([
      "Screen screen:/ L8-8 high",
      "Screen screen:/accounts/:id L9-9 high",
    ]);
    expect(edges(rows, "RENDERS")).toEqual(
      expect.arrayContaining([
        "RENDERS file:src/main.tsx -> symbol:src/App.tsx#App L4-4 medium",
        "RENDERS screen:/ -> symbol:src/Home.tsx#Home L8-8 medium",
        "RENDERS screen:/accounts/:id -> symbol:src/AccountPage.tsx#AccountPage L9-9 medium",
        "RENDERS symbol:src/Home.tsx#Home -> symbol:src/Header.tsx#Header L7-7 medium",
        "RENDERS symbol:src/AccountPage.tsx#AccountPage -> symbol:src/Header.tsx#Header L12-12 medium",
      ]),
    );
    expect(edges(rows, "NAVIGATES_TO")).toEqual([
      "NAVIGATES_TO symbol:src/Home.tsx#Home -> screen:/accounts/:id L8-8 medium",
    ]);
  });
});

describe("harness re ui inventory", () => {
  it("screens from routes with the components they render, the APIs they call, navigation and tokens", async () => {
    const d = scratch(join(FIXTURES, "ui"), { git: true });
    const inv = await uiInventory(d);
    expect(inv.screens).toEqual([
      {
        id: "index",
        route: "/",
        component: "Home",
        citation: "src/App.tsx:L8",
        params: [],
        components: ["Header"],
        apis: [],
      },
      {
        id: "accounts-id",
        route: "/accounts/:id",
        component: "AccountPage",
        citation: "src/App.tsx:L9",
        params: ["id"],
        components: ["Header"],
        apis: [{ method: "GET", url: "/api/accounts/{}", citation: "src/api.ts:L2" }],
      },
    ]);
    expect(inv.navigation).toEqual([
      { from: "index", to: "accounts-id", citation: "src/Home.tsx:L8" },
    ]);
    expect(inv.tokens).toEqual([
      { name: "--text", value: "#1a1a1a", citation: "src/styles.css:L2" },
      { name: "--accent", value: "#0b57d0", citation: "src/styles.css:L3" },
    ]);
    expect(JSON.parse(read(d, ".harness/re/ui/screens.json"))).toEqual(inv);
    const flow = read(d, ".harness/re/ui/screen-flow.drawio");
    expect(flow).toMatch(/^<mxfile/);
    expect(flow).toContain('value="/accounts/:id (AccountPage)"');
    expect(flow).toMatch(/edge="1" source="s-index" target="s-accounts-id"/);
  });

  it("an app without a router is one screen: the component the entry renders (sample-react-web)", async () => {
    const d = scratch(join(REPO_FIXTURES, "sample-react-web"), { git: true });
    const inv = await uiInventory(d);
    expect(inv.screens).toEqual([
      {
        id: "index",
        route: "/",
        component: "App",
        citation: "src/main.tsx:L10",
        params: [],
        components: ["AccountPage"],
        apis: [{ method: "GET", url: "/api/accounts/{}", citation: "src/api.ts:L19" }],
      },
    ]);
    expect(inv.tokens.map((t) => t.name)).toEqual([
      "--text",
      "--muted",
      "--background",
      "--accent",
    ]);
  });
});

describe("harness re ui capture", () => {
  it("screenshots each screen from the running app; a route with a parameter needs it; checks each PNG", async () => {
    const d = scratch(join(FIXTURES, "ui"), { git: true });
    await uiInventory(d);
    const pw = fakePlaywright();
    const r = await uiCapture(d, { base: "http://127.0.0.1:4173", playwright: pw.bin });
    expect(r.captured).toEqual(["index"]);
    expect(r.notReached).toEqual([
      { id: "accounts-id", reason: "the route needs :id (give --param id=<value>)" },
    ]);
    expect(pw.calls().map((a) => a.slice(0, 3))).toEqual([
      ["screenshot", "--full-page", "http://127.0.0.1:4173/"],
    ]);
    const again = await uiCapture(d, {
      base: "http://localhost:4173/app/",
      playwright: pw.bin,
      params: { id: "1" },
    });
    expect(again.captured).toEqual(["index", "accounts-id"]);
    expect(
      pw
        .calls()
        .slice(1)
        .map((a) => a[2]),
    ).toEqual(["http://localhost:4173/app/", "http://localhost:4173/app/accounts/1"]);
    const inv = JSON.parse(read(d, ".harness/re/ui/screens.json"));
    expect(inv.screens.map((s: { screenshot?: string }) => s.screenshot)).toEqual([
      "screenshots/index.png",
      "screenshots/accounts-id.png",
    ]);
    expect(existsSync(join(d, ".harness/re/ui/screenshots/accounts-id.png"))).toBe(true);

    const bad = await uiCapture(d, {
      base: "http://127.0.0.1:4173",
      playwright: fakePlaywright("text").bin,
    });
    expect(bad.notReached[0]).toEqual({ id: "index", reason: "the capture is not a PNG" });
  });

  it("refuses a base outside the test environment and screens.json entries it cannot trust", async () => {
    const d = scratch(join(FIXTURES, "ui"), { git: true });
    await uiInventory(d);
    const pw = fakePlaywright();
    await expect(uiCapture(d, { base: "https://example.com", playwright: pw.bin })).rejects.toThrow(
      "refused: capture runs against the app in your test environment (http://localhost or http://127.0.0.1), not https://example.com",
    );
    put(
      d,
      ".harness/re/ui/screens.json",
      JSON.stringify({
        schemaVersion: 1,
        screens: [
          { id: "../../evil", route: "/", component: "X", params: [] },
          { id: "ok", route: "//evil.example/x", component: "Y", params: [] },
        ],
        navigation: [],
        tokens: [],
      }),
    );
    const r = await uiCapture(d, { base: "http://127.0.0.1:4173", playwright: pw.bin });
    expect(r.captured).toEqual([]);
    expect(r.notReached).toEqual([
      { id: "../../evil", reason: "the id is not lower-case letters, digits and hyphens" },
      { id: "ok", reason: "the route is not a path on the app (/…)" },
    ]);
  });

  it.skipIf(!process.env["HARNESS_PLAYWRIGHT"])(
    "captures a real page with Playwright (HARNESS_PLAYWRIGHT=/path/to/playwright)",
    async () => {
      const server = createServer((_, res) => {
        res.writeHead(200, { "content-type": "text/html" });
        res.end("<!doctype html><title>Accounts</title><h1>Accounts</h1>");
      });
      await new Promise<void>((ok) => server.listen(0, "127.0.0.1", ok));
      const port = (server.address() as { port: number }).port;
      try {
        const d = scratch(join(REPO_FIXTURES, "sample-react-web"), { git: true });
        await uiInventory(d);
        const r = await uiCapture(d, {
          base: `http://127.0.0.1:${port}`,
          playwright: process.env["HARNESS_PLAYWRIGHT"] as string,
        });
        expect(r).toMatchObject({ captured: ["index"], notReached: [] });
        const png = readFileSync(join(d, ".harness/re/ui/screenshots/index.png"));
        expect(png.subarray(0, 8)).toEqual(PNG.subarray(0, 8));
      } finally {
        server.close();
      }
    },
    120_000,
  );
});

describe("harness re ui catalogue", () => {
  it("an HTML catalogue with a CSP, every agent-written string escaped, and Figma frames as a file", async () => {
    const d = scratch(join(FIXTURES, "ui"), { git: true });
    put(
      d,
      ".harness/re/ui/screens.json",
      JSON.stringify({
        schemaVersion: 1,
        screens: [
          {
            id: "index",
            route: "/",
            component: "<script>alert(1)</script>",
            citation: "src/App.tsx:L8",
            params: [],
            components: ["Header"],
            apis: [{ method: "GET", url: "/api/x?a=1&b=2", citation: "src/api.ts:L2" }],
            screenshot: "screenshots/index.png",
          },
          {
            id: "away",
            route: "/away",
            component: "Away",
            params: [],
            components: [],
            apis: [],
            screenshot: "../../../etc/passwd",
          },
        ],
        navigation: [{ from: "index", to: "away", citation: "src/Home.tsx:L8" }],
        tokens: [{ name: "--text", value: "#1a1a1a", citation: "src/styles.css:L2" }],
      }),
    );
    put(d, ".harness/re/ui/screenshots/index.png", "");
    writeFileSync(join(d, ".harness/re/ui/screenshots/index.png"), PNG);
    const r = uiCatalogue(d);
    expect(r).toMatchObject({ screens: 2, captured: 1 });
    const html = read(d, ".harness/re/ui/catalogue/index.html");
    expect(html).toContain(
      `<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src 'self'; style-src 'unsafe-inline'">`,
    );
    expect(html).toContain("&lt;script&gt;alert(1)&lt;/script&gt;");
    expect(html).not.toContain("<script");
    expect(html).toContain("/api/x?a=1&amp;b=2");
    expect(html).toContain('<img src="../screenshots/index.png"');
    expect(html).not.toContain("passwd");
    expect(html).toContain("not captured");
    expect(JSON.parse(read(d, ".harness/re/ui/figma-frames.json"))).toEqual({
      schemaVersion: 1,
      note: "Frames per screen with the tokens as variables, for figma-write-frames to create when the Figma MCP write tool is granted (M08 decision 40).",
      frames: [
        { name: "index", route: "/", image: "screenshots/index.png" },
        { name: "away", route: "/away", image: null },
      ],
      variables: [{ name: "text", value: "#1a1a1a" }],
    });
  });

  it("refuses without an inventory", () => {
    const d = scratch(join(FIXTURES, "ui"));
    expect(() => uiCatalogue(d)).toThrow(
      "no UI inventory at .harness/re/ui/screens.json: run harness re ui inventory",
    );
  });
});

describe("capture and catalogue edges", () => {
  const script = (body: string): string => {
    const dir = mkdtempSync(join(tmpdir(), "fake-pw-"));
    const bin = join(dir, "playwright");
    writeFileSync(bin, `#!/usr/bin/env node\n${body}\n`);
    chmodSync(bin, 0o755);
    return bin;
  };

  it("a failing Playwright run is reported per screen; a missing CLI or a bad base refuses", async () => {
    const d = scratch(join(FIXTURES, "ui"), { git: true });
    await uiInventory(d);
    const r = await uiCapture(d, {
      base: "http://127.0.0.1:4173",
      playwright: script('process.stderr.write("first\\nbrowser closed\\n"); process.exit(3);'),
    });
    expect(r.notReached[0]).toEqual({ id: "index", reason: "playwright failed: browser closed" });
    await expect(
      uiCapture(d, {
        base: "http://127.0.0.1:4173",
        playwright: join(tmpdir(), "nope", "playwright"),
      }),
    ).rejects.toThrow(/^refused: the Playwright CLI was not found/);
    await expect(uiCapture(d, { base: "not a url", playwright: "x" })).rejects.toThrow(
      /^refused: capture runs against the app in your test environment/,
    );
    await expect(
      uiCapture(d, { base: "http://user:pw@localhost:1", playwright: "x" }),
    ).rejects.toThrow(/^refused: capture runs/);
  });

  it("an inventory without a UI, and a catalogue of an inventory that is not what it should be", async () => {
    const d = scratch(join(FIXTURES, "rules"), { git: true });
    const inv = await uiInventory(d);
    expect(inv).toMatchObject({ screens: [], navigation: [], tokens: [] });
    put(d, ".harness/re/ui/screens.json", JSON.stringify({ screens: "nope", tokens: 3 }));
    expect(uiCatalogue(d)).toMatchObject({ screens: 0, captured: 0 });
    put(
      d,
      ".harness/re/ui/screens.json",
      JSON.stringify({ screens: [null, 7], navigation: [null] }),
    );
    expect(uiCatalogue(d)).toMatchObject({ screens: 2, captured: 0 });
    expect(read(d, ".harness/re/ui/catalogue/index.html")).toContain("none found");
  });
});

describe("what is not a screen", () => {
  it("routes declared in tests and e2e suites are not the app's screens", async () => {
    const d = scratch(join(FIXTURES, "ui"), { git: true });
    put(
      d,
      "src/__tests__/App.test.tsx",
      'import { Route } from "react-router-dom";\nexport const t = () => <Route path="/only-in-a-test" element={<Home />} />;\n',
    );
    put(
      d,
      "e2e/routes.tsx",
      'import { Route } from "react-router-dom";\nexport const r = <Route path="/e2e-only" element={<Home />} />;\n',
    );
    const inv = await uiInventory(d);
    expect(inv.screens.map((s) => s.route)).toEqual(["/", "/accounts/:id"]);
  });
});
