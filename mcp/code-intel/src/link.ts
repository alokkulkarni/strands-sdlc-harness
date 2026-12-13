// Resolution across files: the repository-wide nodes (Repo, Module, Table, Column, Client) and the edges that need
// more than one file (IMPORTS, CALLS, EXTENDS, IMPLEMENTS, READS, WRITES, CALLS_REMOTE, module CONTAINS). Always
// recomputed from the stored per-file facts, so an update re-parses only changed files and still links them fully.
//
// Confidence (SDD 05 §4, ADR-0008): high when no name has to be guessed (an exact import, the same file, DDL);
// medium when names resolve with scoping evidence (a typed receiver, the same class or package, an imported file);
// low for a name unique in the whole repository. Ambiguous or external names produce no edge.
import { posix } from "node:path";
import type { Ref } from "./extract/facts.js";
import type { Module } from "./repo.js";
import type { Confidence, Gaps, GraphEdge, GraphNode, Span } from "./types.js";
import { beforeQuery } from "./text.js";
import { TEST_PATH } from "./extract/vocab.js";
import { linkOrm, type OrmMapping } from "./orm.js";

export interface LinkFile {
  path: string;
  module: string;
  pkg?: string;
  lines: number;
}

export interface LinkSymbol {
  id: string;
  name: string;
  subkind: string;
  parent: string;
  file: string;
  qualifiedName: string;
}

export interface LinkInput {
  files: LinkFile[];
  modules: Module[];
  symbols: LinkSymbol[];
  refs: { file: string; ref: Ref }[];
  /** Module manifests' line counts (the Module node's source span). */
  manifestLines: Map<string, number>;
}

/** Names with more candidates than this are too ambiguous to resolve (and would make linking quadratic). */
const MAX_CANDIDATES = 64;
/** A call resolving to more targets than this (overloads) links none. */
const MAX_TARGETS = 8;
/** Screens from routes, and links resolved against them, per repository. */
const MAX_SCREENS = 2000;
const MAX_NAVIGATIONS = 20_000;
/** Route patterns tried against link targets in all, before the rest of the links stay unresolved. */
const MAX_PATTERN_TRIES = 2_000_000;
/** A test class named for the code it tests: TestFoo, FooTest, FooTests, FooSpec, FooIT, FooTestCase → Foo. */
const CONVENTION = /^(?:Test([A-Z]\w*)|(\w+?)(?:Tests?|Spec|IT|TestCase))$/;
const CLASSLIKE = new Set(["class", "interface", "enum", "record", "struct", "object", "protocol"]);
const CALLABLE = new Set(["function", "method", "constructor"]);
const EXTENSIONS = [
  "",
  ".ts",
  ".tsx",
  ".mts",
  ".cts",
  ".js",
  ".jsx",
  ".mjs",
  ".cjs",
  "/index.ts",
  "/index.tsx",
  "/index.js",
];

const push = <K, V>(m: Map<K, V[]>, k: K, v: V): void => {
  const a = m.get(k);
  if (a) a.push(v);
  else m.set(k, [v]);
};

export function link(input: LinkInput): {
  nodes: GraphNode[];
  edges: GraphEdge[];
  gaps: Pick<
    Gaps,
    | "ambiguousNames"
    | "ambiguousCalls"
    | "unresolvedChannels"
    | "unresolvedEntities"
    | "testTargetsDropped"
    | "ruleTagsDropped"
  >;
  /** Work counted for the bounds (not stored): route patterns tried against link targets. */
  stats: { patternTries: number };
} {
  const gaps = {
    ambiguousNames: 0,
    ambiguousCalls: 0,
    unresolvedChannels: 0,
    unresolvedEntities: 0,
    testTargetsDropped: 0,
    ruleTagsDropped: 0,
  };
  const nodes: GraphNode[] = [];
  const edges: GraphEdge[] = [];
  const at = (file: string, line: number): Span => ({ file, startLine: line, endLine: line });
  const edge = (
    kind: GraphEdge["kind"],
    from: string,
    to: string,
    source: Span,
    confidence: Confidence,
  ): void => {
    edges.push({ kind, from, to, source, confidence });
  };

  // Repo and modules.
  nodes.push({
    id: "repo:.",
    kind: "Repo",
    name: ".",
    source: { file: ".", startLine: 0, endLine: 0 },
    confidence: "high",
  });
  for (const m of input.modules) {
    const source: Span = m.manifest
      ? { file: m.manifest, startLine: 1, endLine: input.manifestLines.get(m.manifest) ?? 1 }
      : { file: m.dir, startLine: 0, endLine: 0 };
    nodes.push({
      id: m.id,
      kind: "Module",
      name: m.dir,
      ...(m.name ? { qualifiedName: m.name } : {}),
      source,
      confidence: "high",
      ...(m.system ? { props: { system: m.system } } : {}),
    });
    edge("CONTAINS", "repo:.", m.id, source, "high");
  }
  const fileInfo = new Map(input.files.map((f) => [f.path, f]));
  for (const f of input.files)
    edge(
      "CONTAINS",
      f.module,
      `file:${f.path}`,
      { file: f.path, startLine: 1, endLine: Math.max(f.lines, 1) },
      "high",
    );

  // Indexes.
  const byId = new Map(input.symbols.map((s) => [s.id, s]));
  const classesByName = new Map<string, LinkSymbol[]>();
  const classesByFile = new Map<string, LinkSymbol[]>();
  const members = new Map<string, Map<string, LinkSymbol[]>>();
  const topLevel = new Map<string, Map<string, LinkSymbol[]>>(); // file → name → top-level callables
  const byQualified = new Map<string, LinkSymbol[]>();
  for (const s of input.symbols) {
    if (CLASSLIKE.has(s.subkind)) {
      push(classesByName, s.name, s);
      push(classesByFile, `${s.file}\0${s.name}`, s);
    }
    if (s.parent.startsWith("file:")) push(byQualified, s.qualifiedName, s);
    if (!CALLABLE.has(s.subkind)) continue;
    if (s.parent.startsWith("file:")) {
      const m = topLevel.get(s.file) ?? new Map<string, LinkSymbol[]>();
      push(m, s.name, s);
      topLevel.set(s.file, m);
    } else {
      const m = members.get(s.parent) ?? new Map<string, LinkSymbol[]>();
      push(m, s.name, s);
      members.set(s.parent, m);
    }
  }
  const enclosingClasses = (id: string): string[] => {
    const out: string[] = [];
    for (let s = byId.get(id); s; s = byId.get(s.parent))
      if (CLASSLIKE.has(s.subkind)) out.push(s.id);
    return out;
  };
  const moduleByName = new Map(
    input.modules.filter((m) => m.name).map((m) => [m.name as string, m]),
  );

  // Imports: resolved targets per file (files and modules), and the packages each file imports wholesale.
  const importedFiles = new Map<string, Set<string>>();
  const wildcards = new Map<string, string[]>();
  const explicit = new Map<string, Map<string, LinkSymbol>>(); // file → simple name → class imported by name
  const fileExists = (p: string): boolean => fileInfo.has(p);
  for (const { file, ref } of input.refs) {
    if (ref.kind !== "import") continue;
    const source = at(file, ref.line);
    const target = ((): { to: string; file?: string; confidence: Confidence } | undefined => {
      if (ref.wildcard) {
        push(wildcards, file, ref.target);
        return undefined;
      }
      if (ref.relative) {
        const base = posix.normalize(posix.join(posix.dirname(file), ref.target));
        const hit =
          EXTENSIONS.map((e) => base + e).find(fileExists) ??
          (base.endsWith(".js")
            ? [base.replace(/\.js$/, ".ts"), base.replace(/\.js$/, ".tsx")].find(fileExists)
            : undefined);
        return hit ? { to: `file:${hit}`, file: hit, confidence: "high" } : undefined;
      }
      const pkg = /^package:([\w-]+)\/(.+)$/.exec(ref.target);
      if (pkg) {
        const m = moduleByName.get(pkg[1] ?? "");
        const p = m && posix.normalize(posix.join(m.dir, "lib", pkg[2] ?? ""));
        return p && fileExists(p) ? { to: `file:${p}`, file: p, confidence: "high" } : undefined;
      }
      const cls = byQualified.get(ref.target);
      if (cls?.length === 1 && cls[0]) {
        const s = cls[0];
        const m = explicit.get(file) ?? new Map<string, LinkSymbol>();
        m.set(s.name, s);
        explicit.set(file, m);
        return { to: `file:${s.file}`, file: s.file, confidence: "high" };
      }
      // A package of another module: `import x from "@scope/name"` or `@scope/name/sub`.
      const bare = /^(@[^/]+\/[^/]+|[^@./][^/]*)/.exec(ref.target)?.[1];
      const mod = bare ? moduleByName.get(bare) : undefined;
      return mod && mod.id !== fileInfo.get(file)?.module
        ? { to: mod.id, confidence: "medium" }
        : undefined;
    })();
    if (!target || target.file === file) continue;
    edge("IMPORTS", `file:${file}`, target.to, source, target.confidence);
    if (target.file) {
      const set = importedFiles.get(file) ?? new Set<string>();
      set.add(target.file);
      importedFiles.set(file, set);
    }
  }

  /** A class by simple name, as seen from a file: same file, imported by name, same package, imported package, unique. */
  const resolveClass = (
    name: string,
    file: string,
  ): { s: LinkSymbol; c: Confidence } | undefined => {
    const all = classesByName.get(name);
    if (!all?.length) return undefined;
    const one = (xs: LinkSymbol[], c: Confidence) =>
      xs.length === 1 && xs[0] ? { s: xs[0], c } : undefined;
    // The same file and an explicit import come first (indexed); the ambiguity cap applies only after them.
    const same = classesByFile.get(`${file}\0${name}`);
    if (same?.length) return one(same, "high");
    const imp = explicit.get(file)?.get(name);
    if (imp) return { s: imp, c: "high" };
    if (all.length > MAX_CANDIDATES) {
      gaps.ambiguousNames++;
      return undefined;
    }
    const pkg = fileInfo.get(file)?.pkg;
    const inPkg = pkg ? all.filter((s) => fileInfo.get(s.file)?.pkg === pkg) : [];
    if (inPkg.length) return one(inPkg, "medium");
    const imported = importedFiles.get(file);
    const viaFile = imported ? all.filter((s) => imported.has(s.file)) : [];
    if (viaFile.length) return one(viaFile, "medium");
    const pkgs = wildcards.get(file) ?? [];
    const viaPkg = all.filter((s) => {
      const p = fileInfo.get(s.file)?.pkg;
      return p !== undefined && pkgs.includes(p);
    });
    if (viaPkg.length) return one(viaPkg, "medium");
    return one(all, "low");
  };

  const lower = (a: Confidence, b: Confidence): Confidence =>
    a === "low" || b === "low" ? "low" : a === "medium" || b === "medium" ? "medium" : "high";

  const tables = new Map<
    string,
    {
      def?: { file: string; line: number; endLine: number };
      first: { file: string; line: number };
      /** An ORM mapping: the entity (or join table) mapped to this table, when DDL does not define it. */
      orm?: OrmMapping;
    }
  >();
  const columns = new Map<
    string,
    {
      table: string;
      name: string;
      file: string;
      line: number;
      confidence?: Confidence;
      joins?: string;
    }
  >();
  const clients = new Map<string, { method: string; url: string; file: string; line: number }>();
  const before = (a: { file: string; line: number }, b: { file: string; line: number }): boolean =>
    a.file < b.file || (a.file === b.file && a.line < b.line);

  // Top-level callables unique in the repository, and each file's imported top-level callables (built once per file,
  // each list capped just past MAX_TARGETS): both keep call resolution linear.
  const uniqueTop = new Map<string, LinkSymbol | null>();
  for (const s of input.symbols)
    if (CALLABLE.has(s.subkind) && s.parent.startsWith("file:"))
      uniqueTop.set(s.name, uniqueTop.has(s.name) ? null : s);
  const importedTop = new Map<string, Map<string, LinkSymbol[]>>();
  const importedFor = (file: string): Map<string, LinkSymbol[]> => {
    let m = importedTop.get(file);
    if (m) return m;
    m = new Map<string, LinkSymbol[]>();
    for (const f of importedFiles.get(file) ?? [])
      for (const [name, xs] of topLevel.get(f) ?? []) {
        const list = m.get(name) ?? [];
        if (list.length <= MAX_TARGETS) list.push(...xs.slice(0, MAX_TARGETS + 1 - list.length));
        m.set(name, list);
      }
    importedTop.set(file, m);
    return m;
  };
  const bounded = (
    ids: LinkSymbol[] | undefined,
    c: Confidence,
  ): { ids: LinkSymbol[]; c: Confidence } | undefined => {
    if (!ids?.length) return undefined;
    if (ids.length <= MAX_TARGETS) return { ids, c };
    gaps.ambiguousCalls++;
    return undefined;
  };

  /** A top-level callable by name, as seen from a file: the same file, an imported file, unique in the repository. */
  const resolveTop = (
    name: string,
    file: string,
  ): { ids: LinkSymbol[]; c: Confidence } | undefined => {
    const local = topLevel.get(file)?.get(name);
    if (local?.length) return bounded(local, "medium");
    const imported = importedFor(file).get(name);
    if (imported?.length) return bounded(imported, "medium");
    const only = uniqueTop.get(name);
    return only ? { ids: [only], c: "low" } : undefined;
  };
  /** A component: a function component, else a class component. */
  const resolveComponent = (
    name: string,
    file: string,
  ): { ids: LinkSymbol[]; c: Confidence } | undefined => {
    const fn = resolveTop(name, file);
    if (fn) return fn;
    const cls = resolveClass(name, file);
    return cls ? { ids: [cls.s], c: lower(cls.c, "medium") } : undefined;
  };

  // Screens (SDD 05 §7): one per route path, defined where it is first declared, at most MAX_SCREENS; navigation
  // resolves a link's path against them (`/accounts/1` reaches `/accounts/:id`) through an index by segment count and
  // first literal segment, and at most MAX_NAVIGATIONS links are resolved (rule e).
  const screens = new Map<string, { file: string; line: number; component?: string }>();
  for (const { file, ref } of input.refs) {
    if (ref.kind !== "route") continue;
    const prev = screens.get(ref.path);
    if (prev ? before({ file, line: ref.line }, prev) : screens.size < MAX_SCREENS)
      screens.set(ref.path, {
        file,
        line: ref.line,
        ...(ref.component ? { component: ref.component } : {}),
      });
  }
  const segments = (p: string): string[] => p.split("/").filter(Boolean);
  const literal = (s: string | undefined): string =>
    s === undefined || s.startsWith(":") || s === "*" ? "*" : s;
  const patterns = new Map<string, { path: string; segs: string[] }[]>();
  for (const path of [...screens.keys()].sort()) {
    const segs = segments(path);
    push(patterns, `${segs.length}\0${literal(segs[0])}`, { path, segs });
  }
  let navigations = 0;
  // Resolved once per link target (m4: many links to one path never rescan the screens), and every pattern tried is
  // counted: past MAX_PATTERN_TRIES the rest of the links stay unresolved (rule e).
  const resolved = new Map<string, string | undefined>();
  let tries = 0;
  const screenFor = (to: string): string | undefined => {
    const bare = beforeQuery(to);
    if (screens.has(bare)) return bare;
    if (resolved.has(bare)) return resolved.get(bare);
    const want = segments(bare);
    const fits = (p: { segs: string[] }): boolean =>
      ++tries <= MAX_PATTERN_TRIES &&
      p.segs.every((s, i) => s.startsWith(":") || s === "*" || s === want[i]);
    const path =
      patterns.get(`${want.length}\0${literal(want[0])}`)?.find(fits)?.path ??
      patterns.get(`${want.length}\0*`)?.find(fits)?.path;
    resolved.set(bare, path);
    return path;
  };
  for (const [path, sc] of screens) {
    const id = `screen:${path}`;
    nodes.push({
      id,
      kind: "Screen",
      name: path,
      source: at(sc.file, sc.line),
      confidence: "high",
      props: { path, ...(sc.component ? { component: sc.component } : {}) },
    });
    const target = sc.component ? resolveComponent(sc.component, sc.file) : undefined;
    for (const t of target?.ids ?? []) edge("RENDERS", id, t.id, at(sc.file, sc.line), "medium");
  }

  const channels = new Map<
    string,
    {
      kind: "Topic" | "Queue";
      name: string;
      file: string;
      line: number;
      brokers: Set<string>;
      confidence: Confidence;
      binding: boolean;
      exchange: boolean;
    }
  >();
  const orm: { file: string; ref: Extract<Ref, { kind: "entity" | "ormSet" | "ormTable" }> }[] = [];
  const testsByFile = new Map<string, { id: string; line: number; cls?: string }[]>();
  const rules = new Map<string, { file: string; line: number }>();
  const tokens = new Map<string, { file: string; line: number; value: string }>();
  const tokenUses: { file: string; ref: Extract<Ref, { kind: "tokenUse" }> }[] = [];

  const seenCalls = new Set<string>();
  for (const { file, ref } of input.refs) {
    switch (ref.kind) {
      case "extends":
      case "implements": {
        const r = resolveClass(ref.name, file);
        if (!r || r.s.id === ref.from) break;
        // A class "extending" an interface or protocol implements it (Swift and Kotlin do not mark the difference).
        const from = byId.get(ref.from)?.subkind ?? "";
        const iface = (k: string): boolean => k === "interface" || k === "protocol";
        const kind =
          ref.kind === "implements" || (iface(r.s.subkind) && !iface(from))
            ? "IMPLEMENTS"
            : "EXTENDS";
        edge(kind, ref.from, r.s.id, at(file, ref.line), r.c);
        break;
      }
      case "call": {
        const targets = ((): { ids: LinkSymbol[]; c: Confidence } | undefined => {
          const receiver = ref.receiver?.replace(/^(this|self)$/, "");
          if (ref.receiverType) {
            const cls = resolveClass(ref.receiverType, file);
            const ms = cls ? members.get(cls.s.id)?.get(ref.name) : undefined;
            return cls ? bounded(ms, lower(cls.c, "medium")) : undefined;
          }
          if (receiver) return undefined; // an untyped receiver: a library or an expression we cannot type
          for (const c of enclosingClasses(ref.from)) {
            const ms = members.get(c)?.get(ref.name);
            if (ms?.length) return bounded(ms, "medium");
          }
          return resolveTop(ref.name, file);
        })();
        for (const t of targets?.ids ?? []) {
          if (t.id === ref.from) continue;
          const key = `${ref.from}|${t.id}|${ref.line}`;
          if (seenCalls.has(key)) continue;
          seenCalls.add(key);
          edge("CALLS", ref.from, t.id, at(file, ref.line), targets?.c ?? "low");
        }
        break;
      }
      case "renders": {
        for (const t of resolveComponent(ref.name, file)?.ids ?? [])
          if (t.id !== ref.from) edge("RENDERS", ref.from, t.id, at(file, ref.line), "medium");
        break;
      }
      case "navigates": {
        if (++navigations > MAX_NAVIGATIONS) break;
        const path = screenFor(ref.to);
        if (path) edge("NAVIGATES_TO", ref.from, `screen:${path}`, at(file, ref.line), "medium");
        break;
      }
      case "ddl": {
        const t = tables.get(ref.table);
        const here = { file, line: ref.line, endLine: ref.endLine };
        if (!t) tables.set(ref.table, { def: here, first: here });
        else if (!t.def || before(here, t.def)) {
          t.def = here;
          if (before(here, t.first)) t.first = here;
        }
        for (const c of ref.columns) {
          const id = `column:${ref.table}.${c.name}`;
          const prev = columns.get(id);
          if (!prev || before({ file, line: c.line }, prev))
            columns.set(id, { table: ref.table, name: c.name, file, line: c.line });
        }
        break;
      }
      case "sql": {
        const t = tables.get(ref.table);
        const here = { file, line: ref.line };
        if (!t) tables.set(ref.table, { first: here });
        else if (before(here, t.first)) t.first = here;
        edge(ref.op, ref.from, `table:${ref.table}`, at(file, ref.line), ref.confidence);
        break;
      }
      case "message": {
        if (ref.name === undefined) {
          gaps.unresolvedChannels++;
          break;
        }
        const id = `${ref.channel === "Topic" ? "topic" : "queue"}:${ref.name}`;
        const prev = channels.get(id);
        const here = { file, line: ref.line };
        if (!prev)
          channels.set(id, {
            kind: ref.channel,
            name: ref.name,
            ...here,
            brokers: new Set([ref.broker]),
            confidence: ref.confidence,
            binding: Boolean(ref.binding),
            exchange: Boolean(ref.exchange),
          });
        else {
          if (before(here, prev)) Object.assign(prev, here);
          prev.brokers.add(ref.broker);
          if (ref.confidence === "high") prev.confidence = "high";
          prev.binding ||= Boolean(ref.binding);
          prev.exchange ||= Boolean(ref.exchange);
        }
        edge(ref.op, ref.from, id, at(file, ref.line), ref.confidence);
        break;
      }
      case "entity":
      case "ormSet":
      case "ormTable":
        orm.push({ file, ref });
        break;
      case "test":
        push(testsByFile, file, {
          id: ref.from,
          line: ref.line,
          ...(ref.cls ? { cls: ref.cls } : {}),
        });
        break;
      case "ruleTag": {
        const id = `rule:${ref.rule}`;
        const prev = rules.get(id);
        if (!prev || before({ file, line: ref.line }, prev))
          rules.set(id, { file, line: ref.line });
        edge("IMPLEMENTS_RULE", ref.from, id, at(file, ref.line), "high");
        break;
      }
      case "tokenDef": {
        const prev = tokens.get(ref.name);
        if (!prev || before({ file, line: ref.line }, prev))
          tokens.set(ref.name, { file, line: ref.line, value: ref.value });
        break;
      }
      case "tagsDropped":
        gaps.ruleTagsDropped += ref.count;
        break;
      case "tokenUse":
        tokenUses.push({ file, ref });
        break;
      case "http": {
        const id = `client:${ref.method} ${ref.url}`;
        const prev = clients.get(id);
        if (!prev || before({ file, line: ref.line }, prev))
          clients.set(id, { method: ref.method, url: ref.url, file, line: ref.line });
        edge("CALLS_REMOTE", ref.from, id, at(file, ref.line), "medium");
        break;
      }
      default:
        break;
    }
  }

  linkOrm(orm, {
    resolveClass,
    byId,
    tables,
    columns,
    gaps,
    edge,
    before,
  });

  // TESTED_BY (the simple static form): a test class's code under test by naming convention (FooTest → Foo), and the
  // production files a test file imports; at most MAX_TARGETS per test file, the rest counted.
  for (const [file, cases] of testsByFile) {
    const targets: { to: string; cases: { id: string; line: number }[]; c: Confidence }[] = [];
    const seen = new Set<string>();
    const byCls = new Map<string, { id: string; line: number }[]>();
    for (const c of cases) if (c.cls) push(byCls, c.cls, c);
    for (const [cls, ids] of byCls) {
      const m = CONVENTION.exec(byId.get(cls)?.name ?? "");
      const base = m?.[1] ?? m?.[2];
      const r = base ? resolveClass(base, file) : undefined;
      if (!r || r.s.id === cls || TEST_PATH.test(r.s.file) || seen.has(r.s.id)) continue;
      seen.add(r.s.id);
      targets.push({ to: r.s.id, cases: ids, c: lower(r.c, "medium") });
    }
    for (const f of [...(importedFiles.get(file) ?? [])].sort())
      if (!TEST_PATH.test(f) && !seen.has(`file:${f}`)) {
        seen.add(`file:${f}`);
        targets.push({ to: `file:${f}`, cases, c: "medium" });
      }
    if (targets.length > MAX_TARGETS) gaps.testTargetsDropped += targets.length - MAX_TARGETS;
    for (const t of targets.slice(0, MAX_TARGETS))
      for (const c of t.cases) edge("TESTED_BY", t.to, c.id, at(file, c.line), t.c);
  }

  for (const [id, r] of rules)
    nodes.push({
      id,
      kind: "Rule",
      name: id.slice("rule:".length),
      source: at(r.file, r.line),
      confidence: "high",
    });
  for (const [name, t] of tokens)
    nodes.push({
      id: `token:${name}`,
      kind: "Token",
      name,
      source: at(t.file, t.line),
      confidence: "high",
      props: { value: t.value },
    });
  const seenUses = new Set<string>();
  for (const { file, ref } of tokenUses) {
    const key = `${ref.from}|${ref.name}|${ref.line}`;
    if (!tokens.has(ref.name) || seenUses.has(key)) continue;
    seenUses.add(key);
    edge("USES_TOKEN", ref.from, `token:${ref.name}`, at(file, ref.line), ref.confidence);
  }
  for (const [id, ch] of channels)
    nodes.push({
      id,
      kind: ch.kind,
      name: ch.name,
      source: at(ch.file, ch.line),
      // a binding name stands for a destination in configuration: never high
      confidence: ch.binding && ch.confidence === "high" ? "medium" : ch.confidence,
      props: {
        brokers: [...ch.brokers].sort(),
        ...(ch.binding ? { binding: true } : {}),
        ...(ch.exchange ? { exchange: true } : {}),
      },
    });

  for (const [name, t] of tables) {
    const src = t.def
      ? { file: t.def.file, startLine: t.def.line, endLine: t.def.endLine }
      : at(t.first.file, t.first.line);
    const mapped = t.orm
      ? { orm: { framework: t.orm.framework, ...(t.orm.entity ? { entity: t.orm.entity } : {}) } }
      : {};
    nodes.push({
      id: `table:${name}`,
      kind: "Table",
      name,
      source:
        t.def || !t.orm ? src : { file: t.orm.file, startLine: t.orm.line, endLine: t.orm.endLine },
      confidence: t.def ? "high" : (t.orm?.confidence ?? "medium"),
      props: { defined: Boolean(t.def ?? t.orm), ...mapped },
    });
  }
  for (const [id, c] of columns) {
    nodes.push({
      id,
      kind: "Column",
      name: c.name,
      qualifiedName: `${c.table}.${c.name}`,
      parent: `table:${c.table}`,
      source: at(c.file, c.line),
      confidence: c.confidence ?? "high",
      ...(c.joins ? { props: { joins: c.joins } } : {}),
    });
    edge("CONTAINS", `table:${c.table}`, id, at(c.file, c.line), c.confidence ?? "high");
  }
  for (const [id, c] of clients)
    nodes.push({
      id,
      kind: "Client",
      subkind: c.method,
      name: `${c.method} ${c.url}`,
      source: at(c.file, c.line),
      confidence: "medium",
      props: { method: c.method, url: c.url },
    });
  return { nodes, edges, gaps, stats: { patternTries: Math.min(tries, MAX_PATTERN_TRIES) } };
}
