// The generic extractor: one walk over a file's syntax tree, driven by its language's Spec. Produces the file's own
// graph rows (File, Symbol, Endpoint, Job; CONTAINS, EXPOSES) and the references link.ts resolves.
import { basename } from "node:path";
import type { Node, Tree } from "web-tree-sitter";
import type { Confidence, GraphEdge, GraphNode, Lang, Span } from "../types.js";
import type { FileFacts, Ref } from "./facts.js";
import { scanInjection } from "./injection.js";
import { isBooleanOp, simpleType, type Annotation, type Siblings, type Spec } from "./spec.js";
import { looksLikeSql, scanDdl, scanSql } from "./sql.js";
import { stringValue } from "./strings.js";
import { lineIndex } from "../text.js";
import { annotatedRoutes, callRoute, clientCall } from "./web.js";
import type { EntityColumn } from "./facts.js";
import type { AnnValue } from "./spec.js";
import {
  argList,
  argValue,
  callChannels,
  efEntityOf,
  listenerChannels,
  repositoryEntity,
  resolveName,
  testCall,
  testFramework,
  TEST_PATH,
  VAR_USE,
  type Channel,
} from "./vocab.js";

interface Scope {
  id: string;
  chain: string[];
  parent?: Scope;
  types: Map<string, string>;
  /** The nearest class-like scope (members resolve against it). */
  cls?: Scope;
  anns: Annotation[];
  /** An XCTestCase subclass (its test* methods are test cases). */
  xctest?: boolean;
  /** An EF Core IEntityTypeConfiguration<T>: the entity its `builder.ToTable(…)` maps. */
  efConfig?: string;
}

/** A column of an entity whose name may be a constant (resolved after the walk). */
interface PendingColumn extends Omit<EntityColumn, "name" | "explicit"> {
  value?: AnnValue;
  field: string;
}

const NUMBERS = new Set([
  "decimal_integer_literal",
  "decimal_floating_point_literal",
  "hex_integer_literal",
  "number",
  "integer_literal",
  "real_literal",
  "number_literal",
  "float_literal",
]);
const FIELDS = new Set([
  "identifier",
  "field_access",
  "member_expression",
  "simple_identifier",
  "navigation_expression",
  "member_access_expression",
]);
const COMPARISONS = new Set(["<", "<=", ">", ">=", "==", "!=", "===", "!=="]);
const CALCULATIONS = new Set(["*", "/", "%"]);
const FLIP: Record<string, string> = { "<": ">", "<=": ">=", ">": "<", ">=": "<=" };

/** Whether a comparison guards a branch that throws (a validation): its `if` within three levels, a small consequence. */
function throwsBranch(node: Node): boolean {
  let p = node.parent;
  for (let i = 0; p && i < 3; i++, p = p.parent) {
    if (!p.type.includes("if")) continue;
    const then = p.childForFieldName("consequence") ?? p.namedChildren[1];
    return Boolean(then && then.endIndex - then.startIndex < 4000 && /\bthrow\b/.test(then.text));
  }
  return false;
}

const CLASSLIKE = new Set(["class", "interface", "enum", "record", "struct", "object", "protocol"]);
const MAX_DEPTH = 1000; // syntax depth walked (deeper subtrees are skipped: generated code, hostile input)

/** The entity of an enclosing `Entity<T>(…)` call (EF Core's lambda form), looked for a few levels up. */
function enclosingEntity(node: Node): string | undefined {
  let p = node.parent;
  for (let i = 0; p && i < 8; i++, p = p.parent) {
    if (p.type !== "invocation_expression") continue;
    const fn = p.childForFieldName("function");
    if (!fn || fn.endIndex - fn.startIndex > 200) continue;
    const m = /\bEntity\s*<\s*([\w.]+)\s*>$/.exec(fn.text);
    if (m) return m[1]?.split(".").pop();
  }
  return undefined;
}

/** Text's line count and non-blank lines. */
export function measure(text: string): { lines: number; loc: number } {
  const all = text.split("\n");
  if (all.length > 1 && all[all.length - 1] === "") all.pop();
  return { lines: all.length, loc: all.filter((l) => l.trim() !== "").length };
}

function fileNode(file: string, language: string | null, lines: number): GraphNode {
  return {
    id: `file:${file}`,
    kind: "File",
    name: basename(file),
    qualifiedName: file,
    source: { file, startLine: 1, endLine: Math.max(lines, 1) },
    confidence: "high",
    ...(language ? { props: { language } } : {}),
  };
}

/** A file no grammar parses: just its File node (it can still be cited). */
export function plainFacts(file: string, text: string): FileFacts {
  const { lines, loc } = measure(text);
  return {
    file,
    language: null,
    lines,
    loc,
    complexity: 0,
    errors: 0,
    deepSubtrees: 0,
    longReceivers: 0,
    nodes: [fileNode(file, null, lines)],
    edges: [],
    refs: [],
    findings: [],
  };
}

/** A .sql file: CREATE TABLE definitions, the tables its statements read and write, findings in its comments. */
export function sqlFacts(file: string, text: string): FileFacts {
  const facts = plainFacts(file, text);
  facts.language = "sql";
  facts.nodes[0] = fileNode(file, "sql", facts.lines);
  const from = `file:${file}`;
  for (const d of scanDdl(text))
    facts.refs.push({
      kind: "ddl",
      from,
      table: d.table,
      columns: d.columns.map((c) => ({ name: c.name, line: c.line + 1 })),
      line: d.line + 1,
      endLine: d.endLine + 1,
    });
  for (const u of scanSql(text))
    facts.refs.push({
      kind: "sql",
      from,
      op: u.op,
      table: u.table,
      line: u.line + 1,
      confidence: "high",
    });
  const lineAt = lineIndex(text);
  for (const m of text.matchAll(/--[^\n]*|\/\*[\s\S]*?(?:\*\/|$)/g))
    facts.findings.push(...scanInjection(m[0], file, lineAt(m.index)));
  return facts;
}

/** Walks a parsed file. The caller owns the tree and deletes it. */
export function walkTree(tree: Tree, spec: Spec, file: string, text: string): FileFacts {
  const lang: Lang = spec.lang;
  const { lines, loc } = measure(text);
  const fileId = `file:${file}`;
  const nodes: GraphNode[] = [fileNode(file, lang, lines)];
  const edges: GraphEdge[] = [];
  const refs: Ref[] = [];
  const findings: FileFacts["findings"] = [];
  const ids = new Set<string>();
  const nextSuffix = new Map<string, number>();
  const pending: {
    ref: Extract<Ref, { kind: "call" }>;
    scope: Scope;
    args?: Node | null | undefined;
  }[] = [];
  // Names resolved after the walk, against the file's string constants and classes (constants may come later).
  const consts = new Map<string, string | null>();
  /** Constants by their declaring class: `Topics.ORDERS` resolves only against class Topics of this file. */
  const qualified = new Map<string, string | null>();
  const channels: { from: string; line: number; c: Channel }[] = [];
  const entities: {
    from: string;
    name: string;
    orm: "jpa" | "ef";
    table?: AnnValue;
    /** JPA `@Entity(name)`: the entity name, the default table name. */
    entityName?: AnnValue;
    unnamedJoins?: number;
    columns: PendingColumn[];
    joinTables: { value: AnnValue; line: number }[];
    line: number;
    endLine: number;
  }[] = [];
  const toTables: { from: string; entity: string; value: AnnValue; line: number }[] = [];
  const testFile = TEST_PATH.test(file);
  let vitest = false;
  let pkg: string | undefined;
  let complexity = 1;
  let errors = 0;
  let deepSubtrees = 0;
  let longReceivers = 0;

  const span = (a: Node, b: Node = a): Span => ({
    file,
    startLine: a.startPosition.row + 1,
    endLine: b.endPosition.row + 1,
  });
  /** id, or id~2, id~3… (a counter per id, so many same-name symbols stay linear). */
  const unique = (id: string): string => {
    let u = id;
    if (ids.has(u)) {
      let i = nextSuffix.get(id) ?? 2;
      while (ids.has(`${id}~${i}`)) i++;
      u = `${id}~${i}`;
      nextSuffix.set(id, i + 1);
    }
    ids.add(u);
    return u;
  };
  const edge = (
    kind: GraphEdge["kind"],
    from: string,
    to: string,
    source: Span,
    confidence: Confidence = "high",
  ) => edges.push({ kind, from, to, source, confidence });

  const endpoint = (
    from: string,
    route: { method: string; path: string; framework: string },
    source: Span,
    confidence: Confidence,
  ): void => {
    const name = `${route.method} ${route.path}`;
    const id = unique(`endpoint:${file}#${name}`);
    nodes.push({
      id,
      kind: "Endpoint",
      subkind: route.method,
      name,
      source,
      confidence,
      props: { method: route.method, path: route.path, framework: route.framework },
    });
    edge("EXPOSES", from, id, source, confidence);
  };

  /** The first string literal in an argument list (searched a few levels deep: `Uri.parse('…')`). */
  const firstString = (args: Node | null | undefined): string | undefined => {
    if (!args) return undefined;
    const queue: [Node, number][] = args.namedChildren.slice(0, 1).map((n) => [n, 0]);
    for (let i = 0; i < queue.length; i++) {
      const [n, d] = queue[i] as [Node, number];
      if (spec.strings.has(n.type)) return stringValue(n.text, lang);
      if (d < 6) for (const c of n.namedChildren) queue.push([c, d + 1]);
    }
    return undefined;
  };

  const visitString = (node: Node, scope: Scope): void => {
    const value = stringValue(node.text, lang);
    const line = node.startPosition.row + 1;
    if (looksLikeSql(value))
      for (const u of scanSql(value))
        refs.push({
          kind: "sql",
          from: scope.id,
          op: u.op,
          table: u.table,
          line: line + u.line,
          confidence: "medium",
        });
    findings.push(...scanInjection(value, file, line));
    if (
      (lang === "typescript" || lang === "tsx" || lang === "javascript") &&
      value.includes("var(")
    )
      for (const m of value.matchAll(VAR_USE))
        refs.push({
          kind: "tokenUse",
          from: scope.id,
          name: m[1] as string,
          line,
          confidence: "medium",
        });
  };

  /** A test case: its Test node (the file's, like a Job), contained by its method or enclosing scope. */
  const testCase = (
    parent: string,
    name: string,
    source: Span,
    framework: string,
    cls?: string,
  ): void => {
    const id = unique(`test:${file}#${name}`);
    nodes.push({
      id,
      kind: "Test",
      name,
      parent,
      source,
      confidence: "high",
      props: { framework },
    });
    edge("CONTAINS", parent, id, source);
    refs.push({ kind: "test", from: id, ...(cls ? { cls } : {}), line: source.startLine });
  };

  /** ORM facts a declaration states: a JPA @Entity, a Spring Data repository, an EF Core entity. */
  const ormFacts = (
    node: Node,
    id: string,
    name: string,
    anns: Annotation[],
    source: Span,
    h: ReturnType<NonNullable<Spec["heritage"]>> | undefined,
  ): void => {
    if (lang === "java" || lang === "kotlin")
      for (const t of [...(h?.extends ?? []), ...(h?.implements ?? [])]) {
        const entity = repositoryEntity(t);
        if (entity)
          refs.push({ kind: "ormSet", from: id, entity, orm: "jpa", line: source.startLine });
      }
    const value = (a: Annotation | undefined, ...keys: string[]): AnnValue | undefined => {
      for (const k of keys) if (a?.values?.[k]?.length) return a.values[k]?.[0];
      return undefined;
    };
    const tableAnn = anns.find((a) => a.name === "Table");
    if ((lang === "java" || lang === "kotlin") && anns.some((a) => a.name === "Entity")) {
      const columns: PendingColumn[] = [];
      const joinTables: { value: AnnValue; line: number }[] = [];
      let unnamedJoins = 0;
      for (const f of lang === "java"
        ? (node.childForFieldName("body")?.namedChildren ?? [])
        : []) {
        if (f.type !== "field_declaration") continue;
        const fa = spec.annotations?.(f) ?? [];
        const decl = f.namedChildren.find((c) => c.type === "variable_declarator");
        const fieldName = decl?.childForFieldName("name")?.text ?? "";
        const line = f.startPosition.row + 1;
        if (!fieldName || fa.some((a) => a.name === "Transient")) continue;
        const col = fa.find((a) => a.name === "Column");
        const join = fa.find((a) => a.name === "JoinColumn");
        const jt = value(
          fa.find((a) => a.name === "JoinTable"),
          "name",
        );
        if (jt) joinTables.push({ value: jt, line });
        if (join) {
          const v = value(join, "name");
          // JPA's default join column is <field>_<referenced key>: not guessed, counted.
          if (!v) {
            unnamedJoins++;
            continue;
          }
          columns.push({
            field: fieldName,
            line,
            ...(v ? { value: v } : {}),
            joins: simpleType(f.childForFieldName("type")?.text ?? ""),
          });
        } else if (col || fa.some((a) => a.name === "Id")) {
          const v = value(col, "name");
          columns.push({ field: fieldName, line, ...(v ? { value: v } : {}) });
        }
      }
      const t = value(tableAnn, "name");
      const entityName = value(
        anns.find((a) => a.name === "Entity"),
        "name",
      );
      entities.push({
        from: id,
        name,
        orm: "jpa",
        ...(t ? { table: t } : {}),
        ...(entityName ? { entityName } : {}),
        unnamedJoins,
        columns,
        joinTables,
        line: source.startLine,
        endLine: source.endLine,
      });
    }
    if (lang === "csharp") {
      const columns: PendingColumn[] = [];
      for (const p of node.childForFieldName("body")?.namedChildren ?? []) {
        if (p.type !== "property_declaration") continue;
        const pa = spec.annotations?.(p) ?? [];
        const col = pa.find((a) => a.name === "Column");
        if (!col && !pa.some((a) => a.name === "Key")) continue;
        const v = value(col, "", "Name");
        columns.push({
          field: p.childForFieldName("name")?.text ?? "",
          line: p.startPosition.row + 1,
          ...(v ? { value: v } : {}),
        });
      }
      if (tableAnn || columns.length) {
        const t = value(tableAnn, "", "Name");
        entities.push({
          from: id,
          name,
          orm: "ef",
          ...(t ? { table: t } : {}),
          columns,
          joinTables: [],
          line: source.startLine,
          endLine: source.endLine,
        });
      }
    }
  };

  const visitSymbol = (
    node: Node,
    scope: Scope,
    decl: NonNullable<ReturnType<Spec["symbol"]>>,
    ctx: Siblings,
  ): Scope => {
    const chain = [...scope.chain, decl.name];
    const local = chain.join(".");
    const id = unique(`symbol:${file}#${local}`);
    const anns = spec.annotations?.(node, ctx) ?? [];
    const source = span(node, decl.end);
    const props: Record<string, unknown> = {};
    if (anns.length) props["annotations"] = anns.map((a) => a.name);
    if (spec.entry?.(node, decl, anns)) props["entry"] = true;
    nodes.push({
      id,
      kind: "Symbol",
      subkind: decl.subkind,
      name: decl.name,
      qualifiedName: pkg ? `${pkg}.${local}` : local,
      parent: scope.id,
      source,
      confidence: "high",
      ...(Object.keys(props).length ? { props } : {}),
    });
    edge("CONTAINS", scope.id, id, source);
    const h = spec.heritage?.(node);
    const line = node.startPosition.row + 1;
    for (const name of h?.extends ?? [])
      refs.push({ kind: "extends", from: id, name: simpleType(name), line });
    for (const name of h?.implements ?? [])
      refs.push({ kind: "implements", from: id, name: simpleType(name), line });
    const isClass = CLASSLIKE.has(decl.subkind);
    if (isClass) ormFacts(node, id, decl.name, anns, source, h);
    for (const c of listenerChannels(anns)) channels.push({ from: id, line, c });
    if (!isClass) {
      const framework =
        testFramework(lang, anns) ??
        (lang === "swift" && scope.cls?.xctest && /^test/.test(decl.name) ? "xctest" : undefined);
      if (framework) testCase(id, local, source, framework, scope.cls?.id);
    }
    if (!isClass && scope.cls) {
      const clsName = scope.cls.chain[scope.cls.chain.length - 1] ?? "";
      for (const r of annotatedRoutes(scope.cls.anns, anns, clsName))
        endpoint(id, r, source, "high");
    }
    const scheduled = anns.find((a) => a.name === "Scheduled");
    if (scheduled) {
      const jobId = unique(`job:${file}#${local}`);
      const schedule =
        scheduled.pairs["cron"] ??
        scheduled.pairs["fixedRate"] ??
        scheduled.pairs["fixedDelay"] ??
        scheduled.args[0] ??
        "";
      nodes.push({
        id: jobId,
        kind: "Job",
        name: local,
        source,
        confidence: "high",
        props: { schedule },
      });
      edge("CONTAINS", id, jobId, source);
    }
    const next: Scope = { id, chain, parent: scope, types: new Map(), anns };
    next.cls = isClass ? next : scope.cls;
    if (isClass && lang === "csharp")
      for (const t of h?.implements ?? []) {
        const m = /^(?:[\w.]+\.)?IEntityTypeConfiguration\s*<\s*([\w.]+)/.exec(t.slice(0, 300));
        if (m) next.efConfig = m[1]?.split(".").pop();
      }
    if (
      isClass &&
      lang === "swift" &&
      [...(h?.extends ?? []), ...(h?.implements ?? [])].some((t) => simpleType(t) === "XCTestCase")
    )
      next.xctest = true;
    return next;
  };

  const visitCall = (
    node: Node,
    scope: Scope,
    call: NonNullable<ReturnType<Spec["call"]>>,
  ): void => {
    const line = node.startPosition.row + 1;
    if (!call.name) return;
    const ref: Extract<Ref, { kind: "call" }> = {
      kind: "call",
      from: scope.id,
      name: call.name,
      ...(call.receiver ? { receiver: call.receiver } : {}),
      line,
    };
    refs.push(ref);
    pending.push({ ref, scope, args: call.args });
    if (testFile && !call.receiver && testCall(lang, call.name)) {
      const first = argList(call.args, spec)[0];
      const v = argValue(first, spec);
      const title = "s" in v && v.s ? v.s.slice(0, 200) : `${call.name}@L${line}`;
      const framework = lang === "dart" ? "dart-test" : vitest ? "vitest" : "js";
      testCase(scope.id, title, span(node), framework);
    }
    if (lang === "csharp" && call.name === "ToTable") {
      // modelBuilder.Entity<T>().ToTable(…), Entity<T>(e => e.ToTable(…)), or an IEntityTypeConfiguration<T>'s
      // builder; any other ToTable names no entity we can read (an empty entity: counted when linked).
      const entity =
        efEntityOf(call.receiver) ?? enclosingEntity(node) ?? scope.cls?.efConfig ?? "";
      toTables.push({
        from: scope.id,
        entity,
        value: argValue(argList(call.args, spec)[0], spec),
        line,
      });
    }
    const value = firstString(call.args);
    const argc = call.args?.namedChildren.filter((c) => !spec.comments.has(c.type)).length ?? 0;
    const route = callRoute(call.name, call.receiver, value, argc);
    if (route)
      endpoint(scope.id, route, span(node), route.framework === "express" ? "medium" : "high");
    // Only fetch and axios read their options (the method); other calls never copy their argument text.
    const options = call.name === "fetch" || call.name === "axios" ? (call.args?.text ?? "") : "";
    const client = clientCall(call.name, call.receiver, value, options);
    if (client)
      refs.push({ kind: "http", from: scope.id, method: client.method, url: client.url, line });
  };

  /** Business-rule candidate sites (SDD 05 §6): field vs literal comparisons (validations when the branch throws),
   * calculations with a numeric literal, named constants. Language-neutral over `binary_expression` nodes. */
  const ruleSites = (node: Node, scope: Scope): void => {
    const line = node.startPosition.row + 1;
    for (const [name, value] of spec.constant?.(node) ?? [])
      if (name && name !== "serialVersionUID")
        // Java serialisation, never a business rule
        refs.push({
          kind: "rule",
          from: scope.id,
          rule: "constant",
          field: name,
          op: "=",
          value,
          line,
        });
    if (node.type !== "binary_expression") return;
    const op = node.childForFieldName("operator")?.type ?? node.child(1)?.type ?? "";
    const left = node.childForFieldName("left") ?? node.namedChildren[0];
    const right = node.childForFieldName("right") ?? node.namedChildren[node.namedChildCount - 1];
    if (!left || !right) return;
    const lit = (n: Node): string | undefined =>
      NUMBERS.has(n.type)
        ? n.text
        : spec.strings.has(n.type)
          ? JSON.stringify(stringValue(n.text, lang))
          : undefined;
    const fieldOf = (n: Node): string | undefined =>
      FIELDS.has(n.type) && n.endIndex - n.startIndex <= 120 ? n.text.split(".").pop() : undefined;
    let f = fieldOf(left);
    let v = lit(right);
    let o = op;
    if (!f || v === undefined) {
      f = fieldOf(right);
      v = lit(left);
      o = FLIP[op] ?? op;
    }
    if (!f || v === undefined) return;
    if (COMPARISONS.has(o)) {
      const norm = o === "===" ? "==" : o === "!==" ? "!=" : o;
      refs.push({
        kind: "rule",
        from: scope.id,
        rule: throwsBranch(node) ? "validation" : "comparison",
        field: f,
        op: norm,
        value: v,
        line,
      });
    } else if (
      CALCULATIONS.has(o) &&
      NUMBERS.has((lit(right) !== undefined ? right : left).type) &&
      !/^[012](\.0+)?$/.test(v)
    )
      refs.push({
        kind: "rule",
        from: scope.id,
        rule: "calculation",
        field: f,
        op: o,
        value: v,
        line,
      });
  };

  /** Visits a node; a declaration whose body is a later sibling (Dart) returns its scope and where it ends. */
  const visit = (
    node: Node,
    scope: Scope,
    depth: number,
    ctx: Siblings,
  ): { scope: Scope; until: number } | undefined => {
    const t = node.type;
    if (node.isError || node.isMissing) errors++;
    if (spec.comments.has(t)) {
      findings.push(...scanInjection(node.text, file, node.startPosition.row + 1));
      return undefined;
    }
    if (spec.strings.has(t)) visitString(node, scope);
    if (spec.decisions.has(t) && (!t.includes("binary") || isBooleanOp(node))) complexity++;
    const p = spec.pkg?.(node);
    if (p) pkg = p;
    for (const imp of spec.imports(node) ?? []) {
      refs.push({ kind: "import", from: fileId, ...imp, line: node.startPosition.row + 1 });
      if (imp.target === "vitest") vitest = true;
    }
    for (const [name, value] of spec.stringConstant?.(node) ?? []) {
      consts.set(name, consts.has(name) && consts.get(name) !== value ? null : value);
      const cls = scope.cls?.chain[scope.cls.chain.length - 1];
      if (cls) {
        const key = `${cls}.${name}`;
        qualified.set(key, qualified.has(key) && qualified.get(key) !== value ? null : value);
      }
    }
    if (lang === "csharp" && t === "property_declaration") {
      const type = node.childForFieldName("type");
      if (type?.type === "generic_name" && type.namedChildren[0]?.text === "DbSet") {
        const arg = type.namedChildren[1]?.namedChildren[0];
        const set = node.childForFieldName("name")?.text;
        if (arg)
          refs.push({
            kind: "ormSet",
            from: scope.id,
            entity: simpleType(arg.text),
            orm: "ef",
            ...(set ? { set } : {}),
            line: node.startPosition.row + 1,
          });
      }
    }
    let inner = scope;
    let sibling: { scope: Scope; until: number } | undefined;
    const decl = spec.symbol(node, ctx);
    if (decl?.name) {
      inner = visitSymbol(node, scope, decl, ctx);
      if (decl.end) sibling = { scope: inner, until: decl.end.endIndex };
    }
    for (const [name, type, where] of spec.typed?.(node) ?? []) {
      if (!name || !type) continue;
      const target = where === "class" ? (scope.cls ?? scope) : scope;
      target.types.set(name, simpleType(type));
    }
    ruleSites(node, scope);
    for (const f of spec.ui?.(node) ?? [])
      refs.push({ ...f, from: scope.id, line: node.startPosition.row + 1 });
    const call = spec.call(node, ctx);
    if (call) {
      if (call.receiver === "…") longReceivers++;
      visitCall(node, scope, call);
    }
    if (depth < MAX_DEPTH) walk(node, inner, depth + 1);
    else if (node.childCount > 0) deepSubtrees++;
    return sibling;
  };

  const walk = (node: Node, scope: Scope, depth: number): void => {
    let carried: { scope: Scope; until: number } | undefined;
    const kids = node.children;
    for (let i = 0; i < kids.length; i++) {
      const child = kids[i] as Node;
      const use = carried ? carried.scope : scope;
      const s = visit(child, use, depth, { kids, i });
      if (carried && child.endIndex >= carried.until) carried = undefined;
      if (s) carried = s;
    }
  };

  const root: Scope = { id: fileId, chain: [], types: new Map(), anns: [] };
  walk(tree.rootNode, root, 0);

  // Receiver types, now every field of every class is known (fields may follow the methods that use them).
  for (const { ref, scope } of pending) {
    const r = ref.receiver?.replace(/^(this|self)\./, "");
    if (!r || /[^\w$]/.test(r)) continue;
    let type: string | undefined;
    for (let s: Scope | undefined = scope; s && !type; s = s.parent) type = s.types.get(r);
    if (type) ref.receiverType = type;
    else if (/^[A-Z]/.test(r)) ref.receiverType = r; // a static call: Money.format(…)
  }

  // Messaging calls, now receivers are typed; then every destination and table name against the file's constants.
  for (const { ref, args } of pending)
    for (const c of callChannels(spec, ref.name, ref.receiver, ref.receiverType, args))
      channels.push({ from: ref.from, line: ref.line, c });
  const resolve = (v: AnnValue): string | undefined => resolveName(v, consts, qualified);
  for (const { from, line, c } of channels)
    for (const v of c.values.length ? c.values : [{ expr: true } as const]) {
      const name = c.requires && resolve(c.requires) === undefined ? undefined : resolve(v);
      refs.push({
        kind: "message",
        from,
        op: c.op,
        channel: c.channel,
        ...(name !== undefined ? { name } : {}),
        broker: c.broker,
        line,
        confidence: c.confidence,
        ...(c.binding ? { binding: true as const } : {}),
        ...(c.exchange ? { exchange: true as const } : {}),
      });
    }
  for (const e of entities) {
    const table = e.table ? resolve(e.table) : undefined;
    const entityName = e.entityName ? resolve(e.entityName) : undefined;
    let dropped = e.unnamedJoins ?? 0;
    refs.push({
      kind: "entity",
      from: e.from,
      name: e.name,
      orm: e.orm,
      ...(table !== undefined ? { table } : {}),
      ...(entityName !== undefined ? { entityName } : {}),
      ...((e.table && table === undefined) || (!e.table && e.entityName && entityName === undefined)
        ? { unresolved: true as const }
        : {}),
      columns: e.columns.flatMap((c): EntityColumn[] => {
        const explicit = c.value ? resolve(c.value) : undefined;
        if (c.value && explicit === undefined) {
          dropped++;
          return [];
        }
        const name = explicit ?? c.field;
        return name
          ? [
              {
                name,
                line: c.line,
                explicit: explicit !== undefined,
                ...(c.joins ? { joins: c.joins } : {}),
              },
            ]
          : [];
      }),
      joinTables: e.joinTables.flatMap((j) => {
        const name = resolve(j.value);
        if (!name) dropped++;
        return name ? [{ name, line: j.line }] : [];
      }),
      ...(dropped ? { dropped } : {}),
      line: e.line,
      endLine: e.endLine,
    });
  }
  for (const t of toTables) {
    const table = resolve(t.value);
    refs.push({
      kind: "ormTable",
      from: t.from,
      entity: t.entity,
      ...(table ? { table } : {}),
      line: t.line,
    });
  }

  return {
    file,
    language: lang,
    ...(pkg ? { pkg } : {}),
    lines,
    loc,
    complexity,
    errors,
    deepSubtrees,
    longReceivers,
    nodes,
    edges,
    refs,
    findings,
  };
}
