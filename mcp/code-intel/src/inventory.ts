// E1 (SDD 05 §2, REQ-RE-001): inventory.json — languages and LOC, builds, modules, entry points, APIs, jobs, delivery files,
// schemas, config, change hotspots and ownership, and the findings in untrusted content. Deterministic: it brings
// the graph up to date (an incremental extract), reads git history, and writes .harness/re/inventory.json and
// history.json. Every entry that is a claim about the code cites its source.
import { extname } from "node:path";
import { deliverySection, type Delivery } from "./delivery.js";
import { GRAMMAR_SOURCES } from "./grammars.js";
import { writeProduct } from "./products.js";
import { GraphStore } from "./graph.js";
import { history, type History } from "./history.js";
import { extract, graphPath, type RunResult } from "./pipeline.js";
import { findModules, listPaths, manifestSystem, moduleIndex, readCandidate } from "./repo.js";
import type { Finding, Gaps, Span } from "./types.js";

/** Languages counted by extension (parsed or not): LOC is reported for all of them. */
const LANGUAGES: Record<string, string> = {
  ".java": "Java",
  ".kt": "Kotlin",
  ".kts": "Kotlin",
  ".cs": "C#",
  ".ts": "TypeScript",
  ".mts": "TypeScript",
  ".cts": "TypeScript",
  ".tsx": "TypeScript",
  ".js": "JavaScript",
  ".jsx": "JavaScript",
  ".mjs": "JavaScript",
  ".cjs": "JavaScript",
  ".swift": "Swift",
  ".dart": "Dart",
  ".py": "Python",
  ".go": "Go",
  ".rb": "Ruby",
  ".php": "PHP",
  ".rs": "Rust",
  ".scala": "Scala",
  ".c": "C",
  ".h": "C",
  ".cpp": "C++",
  ".cbl": "COBOL",
  ".cob": "COBOL",
  ".sql": "SQL",
  ".sh": "Shell",
  ".html": "HTML",
  ".css": "CSS",
  ".scss": "CSS",
};

const SCHEMAS: [RegExp, string][] = [
  [/\.sql$/i, "sql"],
  [/(^|\/)(openapi|swagger)[^/]*\.(ya?ml|json)$/i, "openapi"],
  [/\.proto$/i, "protobuf"],
  [/\.(graphql|gql)$/i, "graphql"],
  [/\.avsc$/i, "avro"],
  [/\.xsd$/i, "xml-schema"],
  [/\.prisma$/i, "prisma"],
  [/(^|\/)db\/migrat|(^|\/)migrations?\//i, "migration"],
];
const CONFIG =
  /(^|\/)(application[\w-]*\.(ya?ml|properties)|appsettings[\w.-]*\.json|\.env\.example|[\w.-]*\.env\.example|bootstrap\.ya?ml|config\/[^/]+\.(ya?ml|json|toml)|Dockerfile|(docker-)?compose[\w.-]*\.ya?ml|settings\.gradle(\.kts)?|gradle\.properties)$/;

export interface Inventory {
  schemaVersion: "1";
  head: string | null;
  totals: { files: number; loc: number; parsedFiles: number };
  languages: { language: string; files: number; loc: number }[];
  builds: { system: string; manifest: string }[];
  modules: {
    id: string;
    dir: string;
    system?: string;
    name?: string;
    files: number;
    loc: number;
    source?: Span;
  }[];
  entryPoints: { id: string; name: string; source: Span }[];
  apis: {
    id: string;
    method: string;
    path: string;
    framework: string;
    handler?: string;
    source: Span;
  }[];
  jobs: { id: string; schedule: string; source: Span }[];
  schemas: { kind: string; path: string }[];
  config: string[];
  /** Dockerfiles, Compose files and CI workflows, and what each builds or runs (D-57, SDD 05 §2). */
  delivery: Delivery;
  hotspots: History["hotspots"];
  ownership: History["ownership"];
  findings: Finding[];
  /** Where the graph is incomplete (each bound that dropped something). */
  gaps: Gaps;
  skipped: RunResult["skipped"];
  grammars: Record<string, string>;
}

/** Writes `.harness/re/<rel>`, refusing a link on the way (rule e2). */
const write = (root: string, rel: string, data: unknown): void =>
  writeProduct(root, rel, `${JSON.stringify(data, null, 2)}\n`);

/** Runs history over the graph's files and writes .harness/re/history.json. */
export function writeHistory(root: string, store: GraphStore): History {
  const files = store.files();
  const modules = findModules(
    files.map((f) => f.path),
    (p) => {
      const c = readCandidate(root, p);
      return "bytes" in c ? c.bytes.toString("utf8") : undefined;
    },
  );
  const moduleFor = moduleIndex(modules);
  const h = history(root, {
    present: new Set(files.map((f) => f.path)),
    complexity: new Map(files.filter((f) => f.language).map((f) => [f.path, f.complexity])),
    moduleOf: (p) => moduleFor(p).id,
  });
  write(root, "history.json", h);
  return h;
}

/** `harness re history`: brings the graph up to date (for complexity), then writes history.json. */
export async function runHistory(root: string): Promise<{ history: History; run: RunResult }> {
  const run = await extract(root);
  const store = new GraphStore(graphPath(root));
  try {
    return { history: writeHistory(root, store), run };
  } finally {
    store.close();
  }
}

/** `harness re inventory`: writes inventory.json (and history.json). */
export async function runInventory(
  root: string,
): Promise<{ inventory: Inventory; run: RunResult }> {
  const run = await extract(root);
  const store = new GraphStore(graphPath(root));
  try {
    const h = writeHistory(root, store);
    const files = store.files();
    const paths = listPaths(root);
    const modules = findModules(paths, (p) => {
      const c = readCandidate(root, p);
      return "bytes" in c ? c.bytes.toString("utf8") : undefined;
    });
    const langs = new Map<string, { files: number; loc: number }>();
    const perModule = new Map<string, { files: number; loc: number }>();
    for (const f of files) {
      const lang = LANGUAGES[extname(f.path).toLowerCase()];
      if (lang) {
        const l = langs.get(lang) ?? { files: 0, loc: 0 };
        l.files++;
        l.loc += f.loc;
        langs.set(lang, l);
      }
      const m = perModule.get(f.module) ?? { files: 0, loc: 0 };
      m.files++;
      m.loc += f.loc;
      perModule.set(f.module, m);
    }
    const moduleFor = moduleIndex(modules);
    const delivery = deliverySection(
      paths,
      (p) => {
        const c = readCandidate(root, p);
        return "bytes" in c ? { text: c.bytes.toString("utf8") } : { reason: c.reason };
      },
      (p) => moduleFor(p).id,
    );
    const nodes = (kind: string) => store.nodes(kind);
    const handlers = new Map(store.edges("EXPOSES").map((e) => [e.to, e.from]));
    const lineCounts = new Map(files.map((f) => [f.path, f.lines]));
    const lines = (file: string): number => lineCounts.get(file) ?? 1;
    const inventory: Inventory = {
      schemaVersion: "1",
      head: h.head,
      totals: {
        files: files.length,
        loc: files.reduce((s, f) => s + f.loc, 0),
        parsedFiles: files.filter((f) => f.language).length,
      },
      languages: [...langs]
        .map(([language, l]) => ({ language, ...l }))
        .sort((a, b) => b.loc - a.loc || a.language.localeCompare(b.language)),
      builds: paths
        .filter((p) => manifestSystem(p))
        .map((p) => ({ system: manifestSystem(p) as string, manifest: p })),
      modules: modules.map((m) => ({
        id: m.id,
        dir: m.dir,
        ...(m.system ? { system: m.system } : {}),
        ...(m.name ? { name: m.name } : {}),
        ...(perModule.get(m.id) ?? { files: 0, loc: 0 }),
        ...(m.manifest
          ? { source: { file: m.manifest, startLine: 1, endLine: lines(m.manifest) } }
          : {}),
      })),
      entryPoints: [
        ...nodes("Symbol")
          .filter((n) => n.props?.["entry"])
          .map((n) => ({ id: n.id, name: n.qualifiedName ?? n.name, source: n.source })),
        ...packageEntries(
          root,
          modules.flatMap((m) => (m.system === "npm" && m.manifest ? [m.manifest] : [])),
        ),
      ],
      apis: nodes("Endpoint").map((n) => ({
        id: n.id,
        method: String(n.props?.["method"]),
        path: String(n.props?.["path"]),
        framework: String(n.props?.["framework"]),
        ...(handlers.get(n.id) ? { handler: handlers.get(n.id) } : {}),
        source: n.source,
      })),
      jobs: nodes("Job").map((n) => ({
        id: n.id,
        schedule: String(n.props?.["schedule"] ?? ""),
        source: n.source,
      })),
      schemas: files.flatMap((f) => {
        const hit = SCHEMAS.find(([re]) => re.test(f.path));
        return hit ? [{ kind: hit[1], path: f.path }] : [];
      }),
      config: files.filter((f) => CONFIG.test(f.path)).map((f) => f.path),
      delivery,
      hotspots: h.hotspots,
      ownership: h.ownership,
      findings: store.findings(),
      gaps: store.gaps(),
      skipped: run.skipped,
      grammars: GRAMMAR_SOURCES,
    };
    write(root, "inventory.json", inventory);
    return { inventory, run };
  } finally {
    store.close();
  }
}

/** package.json `main` and `bin` entries, cited to their lines. */
function packageEntries(root: string, manifests: string[]): Inventory["entryPoints"] {
  const out: Inventory["entryPoints"] = [];
  for (const file of manifests) {
    const read = readCandidate(root, file);
    if (!("bytes" in read)) continue;
    const text = read.bytes.toString("utf8");
    let json: { main?: unknown; bin?: unknown };
    try {
      json = JSON.parse(text) as typeof json;
    } catch {
      continue;
    }
    const at = (key: string): Span => {
      const line = text.slice(0, Math.max(text.indexOf(`"${key}"`), 0)).split("\n").length;
      return { file, startLine: line, endLine: line };
    };
    if (typeof json.main === "string")
      out.push({ id: `${file}#main`, name: json.main, source: at("main") });
    const bins =
      typeof json.bin === "string"
        ? { bin: json.bin }
        : ((json.bin as Record<string, unknown> | undefined) ?? {});
    for (const [name, target] of Object.entries(bins))
      out.push({ id: `${file}#bin:${name}`, name: String(target), source: at("bin") });
  }
  return out;
}
