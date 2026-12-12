// UI reverse engineering, the deterministic half (SDD 05 §7, REQ-RE-005): the static inventory (screens from routes —
// or, without a router, the component the entry renders — the components each renders, the APIs it calls,
// navigation and design tokens, each cited), screenshots of each screen from the running app (Playwright's own
// `screenshot` command), a screen-flow diagram, and an HTML catalogue plus Figma frames as a file (M08 decision 40:
// figma-write-frames creates them once the Figma write tool is granted). ui-reverse-engineer runs these, captures
// what needs a person (authenticated flows, mobile) and writes the screen concepts.
//
// screens.json is agent-writable, so capture and the catalogue read it as untrusted (REQ-SEC-006, rule e2): ids and
// routes are checked before they become file names and URLs, screenshots must be PNGs under ui/screenshots/, and every
// string in the catalogue is escaped under a CSP that runs no script.
import { execFile } from "node:child_process";
import { closeSync, lstatSync, openSync, readSync, renameSync } from "node:fs";
import { join } from "node:path";
import { promisify } from "node:util";
import { mxfile } from "./drawio.js";
import { GraphStore } from "./graph.js";
import { extract, graphPath, RE_DIR } from "./pipeline.js";
import {
  plainFile,
  ProductError,
  readProduct,
  safeDir,
  safeRemove,
  writeProduct,
} from "./products.js";
import { listPaths, readCandidate } from "./repo.js";
import type { Gaps, GraphEdge, Span } from "./types.js";
import { trimEnd } from "./text.js";

const execFileAsync = promisify(execFile);

export interface UiScreen {
  id: string;
  route: string;
  component: string;
  citation?: string;
  params: string[];
  components: string[];
  apis: { method: string; url: string; citation: string }[];
  screenshot?: string;
}

export interface UiInventory {
  schemaVersion: 1;
  screens: UiScreen[];
  navigation: { from: string; to: string; citation: string }[];
  tokens: { name: string; value: string; citation: string }[];
  gaps: Gaps;
}

const SCREENS = "ui/screens.json";
const ABSENT = `no UI inventory at ${RE_DIR}/${SCREENS}: run harness re ui inventory`;
/** Walks over the graph and lists read from screens.json are bounded (rule e). */
const MAX_WALK = 2000;
const MAX_SCREENS = 2000;
const MAX_TOKENS = 2000;
const MAX_STYLE_FILES = 500;
const SHOT_BYTES = 16 * 1024 * 1024;
const PNG = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
const ID = /^[a-z0-9-]{1,80}$/;
/** A path on the app: no scheme or host, no query (`//evil.example` is a host). */
const ROUTE = /^\/(?!\/)[A-Za-z0-9._~:/*-]{0,200}$/;
const TEST = /(^|\/)(e2e|__tests__|tests?)\/|\.(test|spec)\.[cm]?[jt]sx?$/;
const TOKEN = /^\s*(--[A-Za-z0-9_-]{1,80})\s*:\s*([^;{}]{1,200});/;

const cite = (s: Span): string =>
  s.startLine === s.endLine
    ? `${s.file}:L${s.startLine}`
    : `${s.file}:L${s.startLine}-L${s.endLine}`;

/** `/` → index, `/accounts/:id` → accounts-id. */
function screenId(route: string, taken: Set<string>): string {
  const base =
    route
      .split("/")
      .filter(Boolean)
      .map((s) =>
        s
          .replace(/^:/, "")
          .toLowerCase()
          .replace(/[^a-z0-9]+/g, "-"),
      )
      .join("-")
      .replace(/-+/g, "-")
      .replace(/^-|-$/g, "")
      .slice(0, 70) || "index";
  let id = base;
  for (let n = 2; taken.has(id); n++) id = `${base}-${n}`;
  taken.add(id);
  return id;
}

/** `harness re ui inventory`: writes ui/screens.json and ui/screen-flow.drawio. */
export async function uiInventory(root: string): Promise<UiInventory> {
  await extract(root);
  const store = new GraphStore(graphPath(root), { readOnly: true });
  try {
    const nodes = store.nodes();
    const byId = new Map(nodes.map((n) => [n.id, n]));
    const out = new Map<string, GraphEdge[]>();
    for (const e of store.edges())
      if (
        e.kind === "RENDERS" ||
        e.kind === "CALLS" ||
        e.kind === "CALLS_REMOTE" ||
        e.kind === "NAVIGATES_TO"
      )
        if (out.has(e.from)) out.get(e.from)?.push(e);
        else out.set(e.from, [e]);
    const name = (id: string): string => byId.get(id)?.name ?? id;

    // Screens: routes, else what an entry file renders at module level (not a test's render).
    const roots: { route: string; component: string; label: string; source: Span }[] = [];
    for (const s of nodes
      .filter((n) => n.kind === "Screen" && !TEST.test(n.source.file))
      .sort((a, b) => a.name.localeCompare(b.name))) {
      const to = out.get(s.id)?.find((e) => e.kind === "RENDERS")?.to;
      roots.push({
        route: s.name,
        component: to ?? "",
        label: to ? name(to) : String(s.props?.["component"] ?? ""),
        source: s.source,
      });
    }
    if (!roots.length)
      for (const [from, es] of [...out].sort(([a], [b]) => a.localeCompare(b)))
        if (from.startsWith("file:") && !TEST.test(from.slice(5)))
          for (const e of es)
            if (e.kind === "RENDERS" && byId.get(e.to)?.kind === "Symbol")
              roots.push({ route: "/", component: e.to, label: name(e.to), source: e.source });

    const walk = (start: string, kinds: ReadonlySet<string>): string[] => {
      const seen = new Set([start]);
      const queue = [start];
      for (let i = 0; i < queue.length && seen.size < MAX_WALK; i++)
        for (const e of out.get(queue[i] as string) ?? [])
          if (kinds.has(e.kind) && !seen.has(e.to) && byId.get(e.to)?.kind === "Symbol") {
            seen.add(e.to);
            queue.push(e.to);
          }
      return queue;
    };
    const RENDERS = new Set(["RENDERS"]);
    const REACH = new Set(["RENDERS", "CALLS"]);
    const taken = new Set<string>();
    const reach = new Map<string, Set<string>>();
    const screens: UiScreen[] = roots.slice(0, MAX_SCREENS).map((r) => {
      const id = screenId(r.route, taken);
      const rendered = r.component ? walk(r.component, RENDERS).slice(1) : [];
      const reached = r.component ? walk(r.component, REACH) : [];
      reach.set(id, new Set(r.component ? [r.component, ...rendered] : []));
      const apis = new Map<string, UiScreen["apis"][number]>();
      for (const sym of reached)
        for (const e of out.get(sym) ?? []) {
          const c = byId.get(e.to);
          if (e.kind !== "CALLS_REMOTE" || c?.kind !== "Client") continue;
          const method = String(c.props?.["method"] ?? "");
          const url = String(c.props?.["url"] ?? c.name);
          const key = `${method} ${url}`;
          if (!apis.has(key)) apis.set(key, { method, url, citation: cite(e.source) });
        }
      return {
        id,
        route: r.route,
        component: r.label,
        citation: cite(r.source),
        params: r.route
          .split("/")
          .filter((s) => s.startsWith(":"))
          .map((s) => s.slice(1)),
        components: [...new Set(rendered.map(name))].sort(),
        apis: [...apis.values()].sort((a, b) =>
          `${a.method} ${a.url}`.localeCompare(`${b.method} ${b.url}`),
        ),
      };
    });

    const screenOf = new Map(
      roots.slice(0, MAX_SCREENS).map((r, i) => [`screen:${r.route}`, screens[i]?.id ?? ""]),
    );
    const navigation: UiInventory["navigation"] = [];
    const linked = new Set<string>();
    for (const s of screens)
      for (const sym of reach.get(s.id) ?? [])
        for (const e of out.get(sym) ?? []) {
          const to = e.kind === "NAVIGATES_TO" ? screenOf.get(e.to) : undefined;
          if (!to || linked.has(`${s.id}\0${to}`)) continue;
          linked.add(`${s.id}\0${to}`);
          navigation.push({ from: s.id, to, citation: cite(e.source) });
        }

    const tokens: UiInventory["tokens"] = [];
    const styles = listPaths(root)
      .filter((p) => /\.(css|scss|sass|less)$/.test(p))
      .slice(0, MAX_STYLE_FILES);
    for (const p of styles) {
      const f = readCandidate(root, p);
      if (!("bytes" in f)) continue;
      const lines = f.bytes.toString("utf8").split("\n");
      for (let i = 0; i < lines.length && tokens.length < MAX_TOKENS; i++) {
        const m = TOKEN.exec(lines[i] as string);
        if (m)
          tokens.push({
            name: m[1] as string,
            value: (m[2] as string).trim(),
            citation: `${p}:L${i + 1}`,
          });
      }
    }

    const inv: UiInventory = { schemaVersion: 1, screens, navigation, tokens, gaps: store.gaps() };
    writeProduct(root, SCREENS, `${JSON.stringify(inv, null, 2)}\n`);
    writeProduct(
      root,
      "ui/screen-flow.drawio",
      mxfile(
        "screen flow",
        screens.map((sc) => ({ id: `s-${sc.id}`, label: `${sc.route} (${sc.component})` })),
        navigation.map((n) => ({ from: `s-${n.from}`, to: `s-${n.to}` })),
      ),
    );
    return inv;
  } finally {
    store.close();
  }
}

/** The inventory as written (untrusted): screens, each an object. */
function readScreens(root: string): {
  inv: Record<string, unknown>;
  screens: Record<string, unknown>[];
} {
  const inv = readProduct(root, SCREENS, ABSENT) as Record<string, unknown>;
  const list = Array.isArray(inv?.["screens"]) ? (inv["screens"] as unknown[]) : [];
  return {
    inv,
    screens: list
      .slice(0, MAX_SCREENS)
      .map((s) => (s && typeof s === "object" ? (s as Record<string, unknown>) : {})),
  };
}

const str = (v: unknown): string => (typeof v === "string" ? v : "");

/** Whether a repository-relative file is a PNG within the size cap, reached without a link. */
function isPng(root: string, rel: string): boolean {
  if (!plainFile(root, rel)) return false;
  const path = join(root, rel);
  const size = lstatSync(path).size;
  if (size > SHOT_BYTES || size < PNG.length) return false;
  const head = Buffer.alloc(PNG.length);
  const fd = openSync(path, "r");
  try {
    readSync(fd, head, 0, PNG.length, 0);
  } finally {
    closeSync(fd);
  }
  return head.equals(PNG);
}

/** A screenshot named by screens.json that is a PNG under ui/screenshots/ (no link), or undefined. */
function shot(root: string, v: unknown): string | undefined {
  const p = str(v);
  return /^screenshots\/[a-z0-9-]{1,80}\.png$/.test(p) && isPng(root, `${RE_DIR}/ui/${p}`)
    ? p
    : undefined;
}

/**
 * `harness re ui capture --base <url> [--param name=value]`: one screenshot per screen with Playwright's `screenshot`
 * command (`playwright`, `PLAYWRIGHT`, or the repository's own `npx --no-install playwright`). The base must be the app
 * in the test environment (loopback); screens that need a parameter, or fail, are reported, never guessed.
 */
export async function uiCapture(
  root: string,
  o: { base: string; params?: Record<string, string>; playwright?: string },
): Promise<{ captured: string[]; notReached: { id: string; reason: string }[] }> {
  let base: URL | undefined;
  try {
    base = new URL(o.base);
  } catch {
    base = undefined;
  }
  if (
    !base ||
    !/^https?:$/.test(base.protocol) ||
    !["localhost", "127.0.0.1", "[::1]"].includes(base.hostname) ||
    base.username ||
    base.password
  )
    throw new ProductError(
      `refused: capture runs against the app in your test environment (http://localhost or http://127.0.0.1), not ${o.base}`,
    );
  const prefix = `${base.origin}${trimEnd(base.pathname, "/")}`;
  const { inv, screens } = readScreens(root);
  safeDir(root, `${RE_DIR}/ui/screenshots`);
  const bin = o.playwright ?? process.env["PLAYWRIGHT"];
  const captured: string[] = [];
  const notReached: { id: string; reason: string }[] = [];
  for (const s of screens) {
    const id = str(s["id"]);
    const route = str(s["route"]);
    // A screenshot already there (a manual, authenticated or mobile capture) stays unless a new capture succeeds.
    const kept =
      shot(root, s["screenshot"]) ??
      (ID.test(id) ? shot(root, `screenshots/${id}.png`) : undefined);
    if (kept) s["screenshot"] = kept;
    else delete s["screenshot"];
    if (!ID.test(id)) {
      notReached.push({ id, reason: "the id is not lower-case letters, digits and hyphens" });
      continue;
    }
    if (!ROUTE.test(route)) {
      notReached.push({ id, reason: "the route is not a path on the app (/…)" });
      continue;
    }
    const missing = route
      .split("/")
      .find((seg) => seg.startsWith(":") && o.params?.[seg.slice(1)] === undefined);
    if (missing) {
      notReached.push({
        id,
        reason: `the route needs ${missing} (give --param ${missing.slice(1)}=<value>)`,
      });
      continue;
    }
    const path = route
      .split("/")
      .map((seg) =>
        seg.startsWith(":") ? encodeURIComponent(o.params?.[seg.slice(1)] ?? "") : seg,
      )
      .join("/");
    const url = `${prefix}${path}`;
    const temp = `${RE_DIR}/ui/screenshots/${id}.capture.png`;
    safeRemove(root, temp);
    const args = ["screenshot", "--full-page", url, join(root, temp)];
    const [cmd, argv] = bin ? [bin, args] : ["npx", ["--no-install", "playwright", ...args]];
    try {
      await execFileAsync(cmd, argv, { cwd: root, timeout: 120_000, maxBuffer: 4 * 1024 * 1024 });
    } catch (err) {
      const e = err as NodeJS.ErrnoException & { stderr?: string };
      if (e.code === "ENOENT")
        throw new ProductError(
          `refused: the Playwright CLI was not found (${cmd}): install the app's dev dependencies (it ships @playwright/test), or set PLAYWRIGHT=/path/to/playwright`,
        );
      const last = (e.stderr ?? e.message).trim().split("\n").pop() ?? "";
      notReached.push({ id, reason: `playwright failed: ${last.slice(0, 200)}` });
      continue;
    }
    if (!isPng(root, temp)) {
      safeRemove(root, temp);
      notReached.push({ id, reason: "the capture is not a PNG" });
      continue;
    }
    safeRemove(root, `${RE_DIR}/ui/screenshots/${id}.png`);
    renameSync(join(root, temp), join(root, RE_DIR, "ui", "screenshots", `${id}.png`));
    s["screenshot"] = `screenshots/${id}.png`;
    captured.push(id);
  }
  writeProduct(root, SCREENS, `${JSON.stringify({ ...inv, screens }, null, 2)}\n`);
  return { captured, notReached };
}

const html = (v: unknown): string =>
  str(v)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");

/** `harness re ui catalogue`: ui/catalogue/index.html and ui/figma-frames.json from the inventory. */
export function uiCatalogue(root: string): {
  screens: number;
  captured: number;
  written: string[];
} {
  const { inv, screens } = readScreens(root);
  const list = (v: unknown): Record<string, unknown>[] =>
    Array.isArray(v) ? v.slice(0, MAX_WALK).map((x) => (x && typeof x === "object" ? x : {})) : [];
  const strings = (v: unknown): string[] => (Array.isArray(v) ? v.slice(0, MAX_WALK).map(str) : []);
  const tokens = list(inv["tokens"]).slice(0, MAX_TOKENS);
  const navigation = list(inv["navigation"]);
  const shots = screens.map((s) => shot(root, s["screenshot"]));
  const sections = screens.map((s, i) => {
    const id = str(s["id"]);
    const img = shots[i]
      ? `<img src="../${html(shots[i])}" alt="${html(str(s["route"]))}" width="640">`
      : `<p class="missing">not captured</p>`;
    const comps = strings(s["components"])
      .map((c) => `<li>${html(c)}</li>`)
      .join("");
    const apis = list(s["apis"])
      .map(
        (a) =>
          `<li><code>${html(a["method"])} ${html(a["url"])}</code> <small>${html(a["citation"])}</small></li>`,
      )
      .join("");
    const next = navigation
      .filter((n) => str(n["from"]) === id)
      .map(
        (n) =>
          `<li><a href="#${html(n["to"])}">${html(n["to"])}</a> <small>${html(n["citation"])}</small></li>`,
      )
      .join("");
    return [
      `<section id="${html(id)}">`,
      `<h2>${html(s["route"])} — ${html(s["component"])}</h2>`,
      `<p><small>${html(s["citation"])}</small></p>`,
      img,
      `<h3>Components</h3><ul>${comps || "<li>none found</li>"}</ul>`,
      `<h3>APIs called</h3><ul>${apis || "<li>none found</li>"}</ul>`,
      `<h3>Goes to</h3><ul>${next || "<li>nowhere found</li>"}</ul>`,
      `</section>`,
    ].join("\n");
  });
  const toc = screens
    .map(
      (s) => `<li><a href="#${html(s["id"])}">${html(s["route"])}</a> ${html(s["component"])}</li>`,
    )
    .join("");
  const rows = tokens
    .map(
      (t) =>
        `<tr><td><code>${html(t["name"])}</code></td><td>${html(t["value"])}</td><td><small>${html(t["citation"])}</small></td></tr>`,
    )
    .join("");
  const page = [
    "<!doctype html>",
    '<html lang="en">',
    "<head>",
    '<meta charset="utf-8">',
    `<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src 'self'; style-src 'unsafe-inline'">`,
    "<!-- GENERATED by sdlc-harness — do not edit (harness re ui catalogue) -->",
    "<title>UI catalogue</title>",
    "<style>body{font-family:system-ui,sans-serif;max-width:60rem;margin:2rem auto;padding:0 1rem}section{border-top:1px solid #ccc;padding:1rem 0}img{max-width:100%;border:1px solid #ddd}.missing{color:#a00}</style>",
    "</head>",
    "<body>",
    `<h1>UI catalogue</h1>`,
    `<p>${screens.length} screens, ${shots.filter(Boolean).length} captured. Read from the code (harness re ui inventory) and the running app (harness re ui capture).</p>`,
    `<ul>${toc}</ul>`,
    ...sections,
    `<h2>Design tokens</h2><table>${rows || "<tr><td>none found</td></tr>"}</table>`,
    "</body>",
    "</html>",
    "",
  ].join("\n");
  writeProduct(root, "ui/catalogue/index.html", page);
  writeProduct(
    root,
    "ui/figma-frames.json",
    `${JSON.stringify(
      {
        schemaVersion: 1,
        note: "Frames per screen with the tokens as variables, for figma-write-frames to create when the Figma MCP write tool is granted (M08 decision 40).",
        frames: screens.map((s, i) => ({
          name: str(s["id"]),
          route: str(s["route"]),
          image: shots[i] ?? null,
        })),
        variables: tokens.map((t) => ({
          name: str(t["name"]).replace(/^--/, ""),
          value: str(t["value"]),
        })),
      },
      null,
      2,
    )}\n`,
  );
  return {
    screens: screens.length,
    captured: shots.filter(Boolean).length,
    written: [`${RE_DIR}/ui/catalogue/index.html`, `${RE_DIR}/ui/figma-frames.json`],
  };
}
