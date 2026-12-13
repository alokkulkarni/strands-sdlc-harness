// E6's deterministic half (SDD 05 §2, REQ-RE-003): the four dependency levels as JSON under .harness/re/deps/ —
// libraries (declared, from manifests), modules (imports, calls and supertypes across modules, with coupling metrics
// and cycles), services (endpoints exposed, HTTP clients, and clients matched to endpoints by path) and data (who
// reads and writes each table; shared tables flagged), each also as a draw.io diagram (deps/diagrams/<level>.drawio,
// REQ-RE-003); licences and CVEs joined from syft's SBOM and grype's report when dependency-analyst has run them.
import { GraphStore } from "./graph.js";
import { mxfile, type Box, type Link } from "./drawio.js";
import { libraries } from "./manifests.js";
import { writeProduct } from "./products.js";
import { enrichLibraries, type Enrichment } from "./sbom.js";
import { beforeQuery } from "./text.js";
import { extract, graphPath, RE_DIR, type RunResult } from "./pipeline.js";
import { findModules, listPaths, manifestSystem, moduleIndex, readCandidate } from "./repo.js";
import type { Confidence, Gaps, GraphNode, Span } from "./types.js";

const SAMPLE = 3;

export interface ModuleEdge {
  from: string;
  to: string;
  imports: number;
  calls: number;
  inherits: number;
  /** A few of the edges' sources (the rest are in graph.jsonl). */
  citations: Span[];
}

export interface ChannelUse {
  module: string;
  symbol: string;
  source: Span;
}

export interface MessagingChannel {
  id: string;
  name: string;
  brokers: string[];
  /** A Spring Cloud Stream binding name (its destination is configuration), a RabbitMQ exchange. */
  binding?: true;
  exchange?: true;
  source: Span;
  publishers: ChannelUse[];
  consumers: ChannelUse[];
}

export interface Deps {
  /** Where the graph and these levels are incomplete: the graph's gaps, and whether link matching hit its budget. */
  gaps: Gaps & { linksTruncated: boolean };
  libraries: { note: string } & Enrichment;
  modules: {
    edges: ModuleEdge[];
    metrics: { module: string; afferent: number; efferent: number; instability: number | null }[];
    cycles: string[][];
  };
  services: {
    endpoints: { id: string; module: string; method: string; path: string; source: Span }[];
    clients: {
      id: string;
      module: string;
      method: string;
      url: string;
      callers: { symbol: string; source: Span }[];
    }[];
    links: { client: string; endpoint: string; from: string; to: string; confidence: Confidence }[];
    /** True when matching stopped at its comparison budget (links incomplete). */
    linksTruncated: boolean;
    /** Topics and queues (REQ-RE-003), with the symbols that publish to and consume from each. */
    messaging: { topics: MessagingChannel[]; queues: MessagingChannel[]; note: string };
  };
  data: {
    tables: {
      table: string;
      defined: Span | null;
      readers: { module: string; symbol: string; source: Span }[];
      writers: { module: string; symbol: string; source: Span }[];
      modules: string[];
      shared: boolean;
    }[];
  };
}

export interface Decomposition {
  rule: string;
  gaps: Deps["gaps"];
  candidates: {
    id: string;
    modules: string[];
    writes: string[];
    reads: string[];
    /** Tables only this candidate writes. */
    owns: string[];
    afferent: number;
    efferent: number;
    instability: number | null;
    dependsOn: { candidate: string; imports: number; calls: number; inherits: number }[];
  }[];
  /** Tables written by more than one candidate: the data-ownership moves a decomposition must plan. */
  sharedTables: {
    table: string;
    writers: string[];
    readers: string[];
    excludedWriters: string[];
  }[];
  /** Tables a candidate reads that exactly one other candidate writes. */
  crossReads: { table: string; owner: string; readers: string[] }[];
  /** Tables read and written by no code in the graph. */
  unowned: { table: string; readers: string[]; excludedWriters: string[] }[];
  /** Not proposed, but their table use is reported (test-ness comes from repository paths and names). */
  excluded: { module: string; reason: string; writes: string[]; reads: string[] }[];
}

export const DECOMPOSITION_RULE =
  "one candidate per code module, except that the modules of one dependency cycle form one candidate; test modules (a test or tests path segment, or a name ending in .Tests or .Test) and modules with no module edge and no table use are excluded; excluded modules' table use is reported, not proposed: each excluded module lists its writes and reads, and a table it writes is never owned by a candidate; owns = tables only the candidate writes; shared tables = written by more than one candidate, or by a candidate and an excluded module (named in excludedWriters); cross-context reads = tables a candidate reads that exactly one other candidate writes; unowned = written by no candidate (an excluded writer named) (SDD 06 §7, DEV-057)";

/** A test module: a `test`/`tests` path segment, or a last segment ending in `.Tests`/`.Test` (any case). */
const testModule = (id: string): boolean => {
  const parts = id.replace(/^module:/, "").split("/");
  return parts.some((p) => /^tests?$/i.test(p)) || /\.tests?$/i.test(parts[parts.length - 1] ?? "");
};
const sorted = (xs: Iterable<string>): string[] => [...new Set(xs)].sort();

/**
 * The decomposition proposal (SDD 06 §7 step 1, DEV-057): the evidence migration-planner builds bounded contexts from,
 * computed from the module edges and the data level in one pass each (linear in modules, edges and table uses).
 */
export function decomposition(d: Pick<Deps, "gaps" | "modules" | "data">): Decomposition {
  const all = new Set<string>(d.modules.metrics.map((m) => m.module));
  for (const e of d.modules.edges) all.add(e.from).add(e.to);
  for (const t of d.data.tables) for (const u of [...t.readers, ...t.writers]) all.add(u.module);
  const linked = new Set<string>();
  for (const e of d.modules.edges) linked.add(e.from).add(e.to);
  for (const t of d.data.tables) for (const u of [...t.readers, ...t.writers]) linked.add(u.module);
  const why = new Map<string, string>();
  const code = new Set<string>();
  for (const m of sorted(all)) {
    if (testModule(m)) why.set(m, "a test module");
    else if (!linked.has(m)) why.set(m, "no module edge and no table use");
    else code.add(m);
  }
  // candidates: a cycle's code modules together, every other code module alone; named by the first module
  const of = new Map<string, string>();
  for (const cycle of d.modules.cycles) {
    const members = sorted(cycle.filter((m) => code.has(m)));
    for (const m of members) of.set(m, members[0] as string);
  }
  for (const m of code) if (!of.has(m)) of.set(m, m);
  const members = new Map<string, string[]>();
  for (const m of sorted(code)) {
    const c = of.get(m) as string;
    const list = members.get(c);
    if (list) list.push(m);
    else members.set(c, [m]);
  }
  const writes = new Map<string, Set<string>>();
  const reads = new Map<string, Set<string>>();
  const writersOf = new Map<string, Set<string>>();
  const readersOf = new Map<string, Set<string>>();
  const add = (m: Map<string, Set<string>>, k: string, v: string): void => {
    let set = m.get(k);
    if (!set) m.set(k, (set = new Set()));
    set.add(v);
  };
  // an excluded module's table use is reported against it, never dropped (rule e)
  const excludedWrites = new Map<string, Set<string>>();
  const excludedReads = new Map<string, Set<string>>();
  const excludedWritersOf = new Map<string, Set<string>>();
  for (const t of d.data.tables) {
    for (const u of t.writers) {
      const c = of.get(u.module);
      if (c === undefined) {
        add(excludedWrites, u.module, t.table);
        add(excludedWritersOf, t.table, u.module);
        continue;
      }
      add(writes, c, t.table);
      add(writersOf, t.table, c);
    }
    for (const u of t.readers) {
      const c = of.get(u.module);
      if (c === undefined) {
        add(excludedReads, u.module, t.table);
        continue;
      }
      add(reads, c, t.table);
      add(readersOf, t.table, c);
    }
  }
  const excluded: Decomposition["excluded"] = [...why].map(([module, reason]) => ({
    module,
    reason,
    writes: sorted(excludedWrites.get(module) ?? []),
    reads: sorted(excludedReads.get(module) ?? []),
  }));
  const out = new Map<string, Map<string, { imports: number; calls: number; inherits: number }>>();
  const into = new Map<string, Set<string>>();
  for (const e of d.modules.edges) {
    const from = of.get(e.from);
    const to = of.get(e.to);
    if (from === undefined || to === undefined || from === to) continue;
    let targets = out.get(from);
    if (!targets) out.set(from, (targets = new Map()));
    const w = targets.get(to) ?? { imports: 0, calls: 0, inherits: 0 };
    targets.set(to, {
      imports: w.imports + e.imports,
      calls: w.calls + e.calls,
      inherits: w.inherits + e.inherits,
    });
    add(into, to, from);
  }
  const candidates: Decomposition["candidates"] = [...members.keys()].sort().map((id) => {
    const w = sorted(writes.get(id) ?? []);
    const targets = out.get(id) ?? new Map();
    const afferent = into.get(id)?.size ?? 0;
    const efferent = targets.size;
    return {
      id,
      modules: members.get(id) as string[],
      writes: w,
      reads: sorted(reads.get(id) ?? []),
      owns: w.filter((t) => writersOf.get(t)?.size === 1 && !excludedWritersOf.has(t)),
      afferent,
      efferent,
      instability:
        afferent + efferent === 0
          ? null
          : Math.round((efferent / (afferent + efferent)) * 100) / 100,
      dependsOn: [...targets.keys()]
        .sort()
        .map((candidate) => ({ candidate, ...targets.get(candidate) })),
    };
  });
  const sharedTables: Decomposition["sharedTables"] = [];
  const crossReads: Decomposition["crossReads"] = [];
  const unowned: Decomposition["unowned"] = [];
  const tables = new Set([...writersOf.keys(), ...readersOf.keys(), ...excludedWritersOf.keys()]);
  for (const table of sorted(tables)) {
    const writers = sorted(writersOf.get(table) ?? []);
    const readers = sorted(readersOf.get(table) ?? []);
    const excludedWriters = sorted(excludedWritersOf.get(table) ?? []);
    if (writers.length > 1 || (writers.length === 1 && excludedWriters.length > 0))
      sharedTables.push({ table, writers, readers, excludedWriters });
    else if (writers.length === 1) {
      const others = readers.filter((r) => r !== writers[0]);
      if (others.length) crossReads.push({ table, owner: writers[0] as string, readers: others });
    } else unowned.push({ table, readers, excludedWriters });
  }
  return {
    rule: DECOMPOSITION_RULE,
    gaps: d.gaps,
    candidates,
    sharedTables,
    crossReads,
    unowned,
    excluded,
  };
}

const MAX_COMPARISONS = 1_000_000;
const segments = (u: string): string[] =>
  beforeQuery(u.replace(/^https?:\/\/[^/]+/, ""))
    .split("/")
    .filter(Boolean);
const isParam = (s: string): boolean => /^\{.*\}$/.test(s) || s.startsWith(":");

/** `/api/x/{id}` vs `https://h/api/x/{}`: same segments, any parameter matching any segment. */
export function pathMatches(url: string, path: string): boolean {
  const a = segments(url);
  const b = segments(path);
  return (
    a.length === b.length && a.every((s, i) => isParam(s) || isParam(b[i] as string) || s === b[i])
  );
}

/** Strongly connected groups of more than one module (Tarjan). */
function cycles(nodes: string[], out: Map<string, Set<string>>): string[][] {
  let index = 0;
  const idx = new Map<string, number>();
  const low = new Map<string, number>();
  const stack: string[] = [];
  const on = new Set<string>();
  const found: string[][] = [];
  const visit = (v: string): void => {
    idx.set(v, index);
    low.set(v, index++);
    stack.push(v);
    on.add(v);
    for (const w of out.get(v) ?? []) {
      if (!idx.has(w)) {
        visit(w);
        low.set(v, Math.min(low.get(v) as number, low.get(w) as number));
      } else if (on.has(w)) low.set(v, Math.min(low.get(v) as number, idx.get(w) as number));
    }
    if (low.get(v) === idx.get(v)) {
      const group: string[] = [];
      let w: string;
      do {
        w = stack.pop() as string;
        on.delete(w);
        group.push(w);
      } while (w !== v);
      if (group.length > 1) found.push(group.sort());
    }
  };
  for (const n of nodes) if (!idx.has(n)) visit(n);
  return found.sort((a, b) => (a[0] as string).localeCompare(b[0] as string));
}

export function computeDeps(root: string, store: GraphStore): Deps {
  const files = store.files();
  const moduleOfFile = new Map(files.map((f) => [f.path, f.module]));
  const paths = listPaths(root);
  const read = (p: string): string | undefined => {
    const c = readCandidate(root, p);
    return "bytes" in c ? c.bytes.toString("utf8") : undefined;
  };
  const moduleFor = moduleIndex(findModules(paths, read));
  const moduleOf = (n: GraphNode | undefined): string | undefined =>
    n ? (n.kind === "Module" ? n.id : moduleOfFile.get(n.source.file)) : undefined;
  const byId = new Map(store.nodes().map((n) => [n.id, n]));

  // Libraries.
  const libs = paths
    .filter((p) => manifestSystem(p))
    .flatMap((p) => {
      const text = read(p);
      return text === undefined ? [] : libraries(p, text, moduleFor(p).id);
    });

  // Modules.
  const agg = new Map<string, ModuleEdge>();
  for (const e of store.edges()) {
    const kind =
      e.kind === "IMPORTS"
        ? "imports"
        : e.kind === "CALLS"
          ? "calls"
          : e.kind === "EXTENDS" || e.kind === "IMPLEMENTS"
            ? "inherits"
            : undefined;
    if (!kind) continue;
    const from = moduleOf(byId.get(e.from));
    const to = moduleOf(byId.get(e.to));
    if (!from || !to || from === to) continue;
    const k = `${from}\0${to}`;
    const m = agg.get(k) ?? { from, to, imports: 0, calls: 0, inherits: 0, citations: [] };
    m[kind]++;
    if (m.citations.length < SAMPLE) m.citations.push(e.source);
    agg.set(k, m);
  }
  const moduleEdges = [...agg.values()].sort(
    (a, b) => a.from.localeCompare(b.from) || a.to.localeCompare(b.to),
  );
  const moduleIds = store.nodes("Module").map((n) => n.id);
  const out = new Map<string, Set<string>>();
  for (const e of moduleEdges) out.set(e.from, (out.get(e.from) ?? new Set()).add(e.to));
  const afferent = new Map<string, number>();
  for (const e of moduleEdges) afferent.set(e.to, (afferent.get(e.to) ?? 0) + 1);
  const metrics = moduleIds.map((m) => {
    const ce = out.get(m)?.size ?? 0;
    const ca = afferent.get(m) ?? 0;
    return {
      module: m,
      afferent: ca,
      efferent: ce,
      instability: ca + ce ? Math.round((ce / (ca + ce)) * 100) / 100 : null,
    };
  });

  // Services.
  const endpoints = store.nodes("Endpoint").map((n) => ({
    id: n.id,
    module: moduleOf(n) as string,
    method: String(n.props?.["method"]),
    path: String(n.props?.["path"]),
    source: n.source,
  }));
  const callers = new Map<string, { symbol: string; source: Span }[]>();
  for (const e of store.edges("CALLS_REMOTE")) {
    const list = callers.get(e.to) ?? [];
    list.push({ symbol: e.from, source: e.source });
    callers.set(e.to, list);
  }
  const clients = store.nodes("Client").map((n) => ({
    id: n.id,
    module: moduleOf(byId.get(callers.get(n.id)?.[0]?.symbol ?? "")) ?? (moduleOf(n) as string),
    method: String(n.props?.["method"]),
    url: String(n.props?.["url"]),
    callers: callers.get(n.id) ?? [],
  }));
  // Clients matched to endpoints through an index by segment count and first literal segment, within a comparison
  // budget: a hostile repository cannot make this quadratic; past the budget, linksTruncated says so.
  const buckets = new Map<string, typeof endpoints>();
  const byLength = new Map<number, typeof endpoints>();
  for (const e of endpoints) {
    const segs = segments(e.path);
    const key = `${segs.length}|${isParam(segs[0] ?? "") ? "*" : segs[0]}`;
    const bucket = buckets.get(key) ?? [];
    bucket.push(e);
    buckets.set(key, bucket);
    const same = byLength.get(segs.length) ?? [];
    same.push(e);
    byLength.set(segs.length, same);
  }
  const links: Deps["services"]["links"] = [];
  let budget = MAX_COMPARISONS;
  let linksTruncated = false;
  for (const c of clients) {
    const segs = segments(c.url);
    const first = segs[0] ?? "";
    const candidates = isParam(first)
      ? (byLength.get(segs.length) ?? [])
      : [
          ...(buckets.get(`${segs.length}|${first}`) ?? []),
          ...(buckets.get(`${segs.length}|*`) ?? []),
        ];
    if ((budget -= candidates.length) < 0) {
      linksTruncated = true;
      break;
    }
    for (const e of candidates)
      if (
        (c.method === "ANY" || e.method === "ANY" || c.method === e.method) &&
        pathMatches(c.url, e.path)
      )
        links.push({
          client: c.id,
          endpoint: e.id,
          from: c.module,
          to: e.module,
          confidence: "low",
        });
  }

  // Messaging.
  const usesOf = (kind: "PUBLISHES" | "CONSUMES") => {
    const m = new Map<string, ChannelUse[]>();
    for (const e of store.edges(kind)) {
      const list = m.get(e.to) ?? [];
      list.push({
        module: moduleOf(byId.get(e.from)) ?? moduleOfFile.get(e.source.file) ?? "module:.",
        symbol: e.from,
        source: e.source,
      });
      m.set(e.to, list);
    }
    return m;
  };
  const publishers = usesOf("PUBLISHES");
  const consumers = usesOf("CONSUMES");
  const channelsOf = (kind: "Topic" | "Queue"): MessagingChannel[] =>
    store.nodes(kind).map((n) => ({
      id: n.id,
      name: n.name,
      brokers: (n.props?.["brokers"] as string[] | undefined) ?? [],
      ...(n.props?.["binding"] ? { binding: true as const } : {}),
      ...(n.props?.["exchange"] ? { exchange: true as const } : {}),
      source: n.source,
      publishers: publishers.get(n.id) ?? [],
      consumers: consumers.get(n.id) ?? [],
    }));

  // Data.
  const byTable = (kind: "READS" | "WRITES") => {
    const m = new Map<string, { module: string; symbol: string; source: Span }[]>();
    for (const e of store.edges(kind)) {
      const list = m.get(e.to) ?? [];
      list.push({
        module: moduleOf(byId.get(e.from)) ?? moduleOfFile.get(e.source.file) ?? "module:.",
        symbol: e.from,
        source: e.source,
      });
      m.set(e.to, list);
    }
    return m;
  };
  const reads = byTable("READS");
  const writes = byTable("WRITES");
  const uses = (kind: "READS" | "WRITES", table: string) =>
    (kind === "READS" ? reads : writes).get(table) ?? [];
  const tables = store.nodes("Table").map((t) => {
    const readers = uses("READS", t.id);
    const writers = uses("WRITES", t.id);
    const mods = [...new Set([...readers, ...writers].map((u) => u.module))].sort();
    return {
      table: t.name,
      defined: t.props?.["defined"] ? t.source : null,
      readers,
      writers,
      modules: mods,
      shared: mods.length > 1,
    };
  });

  return {
    gaps: { ...store.gaps(), linksTruncated },
    libraries: {
      note: "Declared in manifests, versions as written. Licences and CVEs from .harness/re/deps/sbom.cdx.json (syft, CycloneDX) and vulns.json (grype) only when harness re deps ran them itself (stamped in provenance.json); a supplied report is unverified and not used.",
      ...enrichLibraries(root, libs),
    },
    modules: { edges: moduleEdges, metrics, cycles: cycles(moduleIds, out) },
    services: {
      endpoints,
      clients,
      links,
      linksTruncated,
      messaging: {
        topics: channelsOf("Topic"),
        queues: channelsOf("Queue"),
        note: "Destinations named by a string literal or a constant of the same file (Spring Kafka, JMS, RabbitMQ and Cloud Stream, Azure Service Bus, kafkajs, amqplib); any other name is counted in gaps.unresolvedChannels, never guessed. A binding is a Spring Cloud Stream binding name (its destination is configuration); an exchange is a RabbitMQ or AMQP exchange.",
      },
    },
    data: { tables },
  };
}

/** `harness re deps`: brings the graph up to date and writes deps/{libraries,modules,services,data,decomposition}.json. */
export async function runDeps(
  root: string,
): Promise<{ deps: Deps; run: RunResult; written: string[]; decomposition: Decomposition }> {
  const run = await extract(root);
  const store = new GraphStore(graphPath(root));
  try {
    const deps = computeDeps(root, store);
    const written: string[] = [];
    for (const level of ["libraries", "modules", "services", "data"] as const) {
      writeProduct(root, `deps/${level}.json`, `${JSON.stringify(deps[level], null, 2)}\n`);
      written.push(`${RE_DIR}/deps/${level}.json`);
    }
    // M12d (DEV-057): the decomposition proposal, from the same graph
    const proposal = decomposition(deps);
    writeProduct(root, "deps/decomposition.json", `${JSON.stringify(proposal, null, 2)}\n`);
    written.push(`${RE_DIR}/deps/decomposition.json`);
    for (const [level, xml] of Object.entries(depsDiagrams(deps))) {
      writeProduct(root, `deps/diagrams/${level}.drawio`, xml);
      written.push(`${RE_DIR}/deps/diagrams/${level}.drawio`);
    }
    return { deps, run, written, decomposition: proposal };
  } finally {
    store.close();
  }
}

/** One draw.io page per level (REQ-RE-003): modules, libraries, endpoints and clients, tables, and what links them. */
export function depsDiagrams(
  d: Deps,
): Record<"libraries" | "modules" | "services" | "data", string> {
  const label = (m: string): string => m.replace(/^module:/, "");
  const ids = new Map<string, string>();
  const box = (key: string, text: string, boxes: Box[]): string => {
    let id = ids.get(key);
    if (!id) {
      id = `n${ids.size + 1}`;
      ids.set(key, id);
      boxes.push({ id, label: text });
    }
    return id;
  };
  const page = (name: string, build: (boxes: Box[], links: Link[]) => void): string => {
    ids.clear();
    const boxes: Box[] = [];
    const links: Link[] = [];
    build(boxes, links);
    return mxfile(`${name} dependencies`, boxes, links);
  };
  return {
    libraries: page("libraries", (boxes, links) => {
      for (const l of d.libraries.libraries) {
        const m = box(l.module, label(l.module), boxes);
        const lib = box(
          `lib:${l.ecosystem}:${l.name}:${l.version ?? ""}`,
          l.version ? `${l.name}@${l.version}` : l.name,
          boxes,
        );
        links.push({ from: m, to: lib, label: l.scope });
      }
    }),
    modules: page("modules", (boxes, links) => {
      for (const m of d.modules.metrics) box(m.module, label(m.module), boxes);
      for (const e of d.modules.edges)
        links.push({ from: box(e.from, label(e.from), boxes), to: box(e.to, label(e.to), boxes) });
    }),
    services: page("services", (boxes, links) => {
      for (const e of d.services.endpoints)
        links.push({
          from: box(e.module, label(e.module), boxes),
          to: box(e.id, `${e.method} ${e.path}`, boxes),
          label: "exposes",
        });
      for (const c of d.services.clients)
        links.push({
          from: box(c.module, label(c.module), boxes),
          to: box(c.id, `${c.method} ${c.url}`, boxes),
          label: "calls",
        });
      for (const l of d.services.links)
        links.push({
          from: box(l.client, l.client, boxes),
          to: box(l.endpoint, l.endpoint, boxes),
        });
      for (const ch of [...d.services.messaging.topics, ...d.services.messaging.queues]) {
        const target = box(ch.id, ch.id, boxes);
        for (const p of ch.publishers)
          links.push({
            from: box(p.module, label(p.module), boxes),
            to: target,
            label: "publishes",
          });
        for (const c of ch.consumers)
          links.push({
            from: box(c.module, label(c.module), boxes),
            to: target,
            label: "consumes",
          });
      }
    }),
    data: page("data", (boxes, links) => {
      for (const t of d.data.tables) {
        const table = box(`table:${t.table}`, t.table, boxes);
        for (const r of t.readers)
          links.push({ from: box(r.module, label(r.module), boxes), to: table, label: "reads" });
        for (const w of t.writers)
          links.push({ from: box(w.module, label(w.module), boxes), to: table, label: "writes" });
      }
    }),
  };
}
