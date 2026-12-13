// graph.sqlite (SDD 05 §4): nodes, edges and findings with source spans and confidence, an FTS5 index over node names,
// the per-file facts an incremental update re-links, and a sorted JSONL export for diffing (graph.jsonl).
//
// node:sqlite, not better-sqlite3: Node 22's built-in SQLite (3.54 on 22.23) has FTS5, and better-sqlite3 needs a
// native install script, which pnpm-workspace.yaml does not allow. node:sqlite is unflagged from Node 22.13 and still
// marked experimental; its one warning is filtered here.
import { existsSync } from "node:fs";
import { createRequire } from "node:module";
import type { DatabaseSync, StatementSync } from "node:sqlite";
import type { Ref } from "./extract/facts.js";
import type { Confidence, Finding, Gaps, GraphEdge, GraphNode, NodeKind, Span } from "./types.js";

export const SCHEMA_VERSION = "4"; // 2: per-file gap counts; 3: index findings(file, start_line); 4: topic:, queue:, test:, rule:, token: ids

const require = createRequire(import.meta.url);

/** Loads node:sqlite without its ExperimentalWarning; refuses clearly on a Node without it (below 22.13). */
export function sqlite(): typeof import("node:sqlite") {
  const emit = process.emitWarning;
  process.emitWarning = ((w: string | Error, ...rest: unknown[]) => {
    if (String(typeof w === "string" ? w : w.message).includes("SQLite")) return;
    (emit as (...a: unknown[]) => void).call(process, w, ...rest);
  }) as typeof process.emitWarning;
  try {
    return require("node:sqlite") as typeof import("node:sqlite");
  } catch (err) {
    /* c8 ignore next 2 */
    throw new Error(
      `reverse engineering needs node:sqlite (Node 22.13 or later; this is ${process.version}): ${(err as Error).message}`,
    );
  } finally {
    process.emitWarning = emit;
  }
}

const DDL = `
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS files (
  path TEXT PRIMARY KEY, module TEXT NOT NULL, language TEXT, sha256 TEXT NOT NULL,
  lines INTEGER NOT NULL, loc INTEGER NOT NULL, complexity INTEGER NOT NULL, errors INTEGER NOT NULL, pkg TEXT,
  deep INTEGER NOT NULL DEFAULT 0, long_receivers INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS nodes (
  id TEXT PRIMARY KEY, kind TEXT NOT NULL, subkind TEXT, name TEXT NOT NULL, qualified_name TEXT, parent TEXT,
  file TEXT NOT NULL, start_line INTEGER NOT NULL, end_line INTEGER NOT NULL, confidence TEXT NOT NULL, props TEXT,
  owner TEXT);
CREATE INDEX IF NOT EXISTS nodes_owner ON nodes(owner);
CREATE INDEX IF NOT EXISTS nodes_kind_name ON nodes(kind, name);
CREATE TABLE IF NOT EXISTS edges (
  kind TEXT NOT NULL, src TEXT NOT NULL, dst TEXT NOT NULL, file TEXT NOT NULL, start_line INTEGER NOT NULL,
  end_line INTEGER NOT NULL, confidence TEXT NOT NULL, props TEXT, owner TEXT);
CREATE UNIQUE INDEX IF NOT EXISTS edges_unique ON edges(kind, src, dst, file, start_line);
CREATE INDEX IF NOT EXISTS edges_src ON edges(src, kind);
CREATE INDEX IF NOT EXISTS edges_dst ON edges(dst, kind);
CREATE INDEX IF NOT EXISTS edges_owner ON edges(owner);
CREATE TABLE IF NOT EXISTS refs (owner TEXT NOT NULL, data TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS refs_owner ON refs(owner);
CREATE TABLE IF NOT EXISTS findings (
  owner TEXT NOT NULL, rule TEXT NOT NULL, file TEXT NOT NULL, start_line INTEGER NOT NULL, end_line INTEGER NOT NULL,
  text TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS findings_owner ON findings(owner);
CREATE INDEX IF NOT EXISTS findings_file ON findings(file, start_line);
CREATE VIRTUAL TABLE IF NOT EXISTS nodes_fts USING fts5(id UNINDEXED, kind UNINDEXED, name, words, qualified_name);
`;

export interface FileRow {
  path: string;
  module: string;
  language: string | null;
  sha256: string;
  lines: number;
  loc: number;
  complexity: number;
  errors: number;
  pkg: string | null;
  deep?: number;
  long_receivers?: number;
}

interface NodeRow {
  id: string;
  kind: string;
  subkind: string | null;
  name: string;
  qualified_name: string | null;
  parent: string | null;
  file: string;
  start_line: number;
  end_line: number;
  confidence: string;
  props: string | null;
}

interface EdgeRow {
  kind: string;
  src: string;
  dst: string;
  file: string;
  start_line: number;
  end_line: number;
  confidence: string;
  props: string | null;
}

/** `OrderService` → `order service`; `find_by_id` → `find by id` (FTS matches words inside names). */
export const words = (name: string): string =>
  name
    .replace(/([a-z0-9])([A-Z])/g, "$1 $2")
    .replace(/([A-Z]+)([A-Z][a-z])/g, "$1 $2")
    .replace(/[^A-Za-z0-9]+/g, " ")
    .trim()
    .toLowerCase();

/** Text values longer than this are cut (and counted): a planted graph cannot make a query return megabytes. */
export const VALUE_CAP = 65_536;
const t = (col: string, as = col): string => `substr(${col}, 1, ${VALUE_CAP + 1}) AS ${as}`;
const i = (col: string, as = col): string => `CAST(${col} AS INTEGER) AS ${as}`;
/** Node columns, text cut just past VALUE_CAP and integers cast (`p` is a table prefix such as "n."). */
const NODE_COLS = (p = ""): string =>
  [
    t(`${p}id`, "id"),
    t(`${p}kind`, "kind"),
    t(`${p}subkind`, "subkind"),
    t(`${p}name`, "name"),
    t(`${p}qualified_name`, "qualified_name"),
    t(`${p}parent`, "parent"),
    t(`${p}file`, "file"),
    i(`${p}start_line`, "start_line"),
    i(`${p}end_line`, "end_line"),
    t(`${p}confidence`, "confidence"),
    t(`${p}props`, "props"),
  ].join(", ");
const EDGE_COLS = [
  t("kind"),
  t("src"),
  t("dst"),
  t("file"),
  i("start_line"),
  i("end_line"),
  t("confidence"),
  t("props"),
].join(", ");
const FINDING_COLS = `${t("rule")}, ${t("file")}, CAST(start_line AS INTEGER) AS startLine, CAST(end_line AS INTEGER) AS endLine, ${t("text")}`;

/** A graph.sqlite that must not be read (a planted view, trigger or virtual table). */
export class GraphRefused extends Error {}

let expectedSchema: Map<string, string | null> | undefined;
const norm = (sql: string | null): string | null =>
  sql === null ? null : sql.replace(/\s+/g, " ").trim();
/** type + name → normalised SQL of every object DDL creates (tables, indexes, the FTS table and its shadows). */
function expected(): Map<string, string | null> {
  if (!expectedSchema) {
    const { DatabaseSync } = sqlite();
    const db = new DatabaseSync(":memory:");
    db.exec(DDL);
    const rows = db.prepare("SELECT type, name, sql FROM sqlite_schema").all() as {
      type: string;
      name: string;
      sql: string | null;
    }[];
    db.close();
    expectedSchema = new Map(rows.map((r) => [`${r.type} ${r.name}`, norm(r.sql)]));
  }
  return expectedSchema;
}

/**
 * Inspects graph.sqlite's schema before anything is queried (sqlite_schema is read without evaluating any object):
 * "hostile" for any object harness re never creates — a view, a trigger, another virtual table, a known name of
 * another type; "stale" when the objects are ours but differ (another schema version); "empty" for a new file.
 */
export function inspectGraph(path: string): {
  status: "ok" | "empty" | "stale" | "hostile";
  object?: string;
} {
  const { DatabaseSync } = sqlite();
  const db = new DatabaseSync(path, { readOnly: true });
  try {
    db.exec("PRAGMA trusted_schema = OFF");
    const want = expected();
    const rows = db
      .prepare(`SELECT type, name, sql FROM sqlite_schema ORDER BY rowid LIMIT ${want.size + 64}`)
      .all() as { type: string; name: string; sql: string | null }[];
    if (rows.length === 0) return { status: "empty" };
    const foreign = rows.filter((r) => !want.has(`${r.type} ${r.name}`));
    const worst = foreign.find((r) => r.type === "view" || r.type === "trigger") ?? foreign[0];
    if (worst) return { status: "hostile", object: `${worst.type} ${worst.name}` };
    if (
      rows.length !== want.size ||
      rows.some((r) => want.get(`${r.type} ${r.name}`) !== norm(r.sql))
    )
      return { status: "stale" };
    return { status: "ok" };
  } finally {
    db.close();
  }
}

const shown = (path: string): string =>
  path.includes(".harness/re/") ? path.slice(path.indexOf(".harness/re/")) : path;
export const hostileMessage = (path: string, object: string): string =>
  `refused: ${shown(path)} has an object harness re never creates (${object}): delete the file and run harness re extract`;

export class GraphStore {
  readonly db: DatabaseSync;
  /** Text values cut at VALUE_CAP (or props dropped) while reading: a result reports it. */
  truncatedValues = 0;
  private readonly insNode: StatementSync;
  private readonly insEdge: StatementSync;

  /** With `readOnly`, the file is opened read-only and nothing is created (the MCP server never writes). */
  /**
   * An existing file is inspected first (inspectGraph): a hostile one is refused before any query, and a read-only
   * open also refuses another schema version. The connection never trusts the schema (trusted_schema off) and a
   * read-only one cannot write (query_only).
   */
  constructor(path: string, o: { readOnly?: boolean } = {}) {
    const { DatabaseSync } = sqlite();
    if (path !== ":memory:" && existsSync(path)) {
      const s = inspectGraph(path);
      if (s.status === "hostile") throw new GraphRefused(hostileMessage(path, s.object as string));
      if (o.readOnly && s.status !== "ok")
        throw new GraphRefused(
          `the code graph at ${shown(path)} is from another harness version or was changed: run harness re extract`,
        );
    }
    this.db = o.readOnly ? new DatabaseSync(path, { readOnly: true }) : new DatabaseSync(path);
    this.db.exec("PRAGMA trusted_schema = OFF");
    if (o.readOnly) this.db.exec("PRAGMA query_only = ON");
    else this.db.exec(DDL);
    this.insNode = this.db.prepare(
      "INSERT OR REPLACE INTO nodes VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
    );
    this.insEdge = this.db.prepare(
      "INSERT OR IGNORE INTO edges VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
    );
  }

  close(): void {
    this.db.close();
  }

  /** A text value within VALUE_CAP (cut and counted when longer). */
  private clip<T extends string | null>(v: T): T {
    if (typeof v === "string" && v.length > VALUE_CAP) {
      this.truncatedValues++;
      return v.slice(0, VALUE_CAP) as T;
    }
    return v;
  }

  private propsOf(raw: string | null): Record<string, unknown> | undefined {
    if (!raw) return undefined;
    if (raw.length > VALUE_CAP) {
      this.truncatedValues++;
      return { truncated: true };
    }
    try {
      return JSON.parse(raw) as Record<string, unknown>;
    } catch {
      this.truncatedValues++;
      return { truncated: true };
    }
  }

  private toNode(r: NodeRow): GraphNode {
    const props = this.propsOf(r.props);
    const subkind = this.clip(r.subkind);
    const qualified = this.clip(r.qualified_name);
    const parent = this.clip(r.parent);
    return {
      id: this.clip(r.id),
      kind: this.clip(r.kind) as NodeKind,
      ...(subkind ? { subkind } : {}),
      name: this.clip(r.name),
      ...(qualified ? { qualifiedName: qualified } : {}),
      ...(parent ? { parent } : {}),
      source: { file: this.clip(r.file), startLine: r.start_line, endLine: r.end_line },
      confidence: this.clip(r.confidence) as Confidence,
      ...(props ? { props } : {}),
    };
  }

  private toEdge(r: EdgeRow): GraphEdge {
    const props = this.propsOf(r.props);
    return {
      kind: this.clip(r.kind) as GraphEdge["kind"],
      from: this.clip(r.src),
      to: this.clip(r.dst),
      source: { file: this.clip(r.file), startLine: r.start_line, endLine: r.end_line },
      confidence: this.clip(r.confidence) as Confidence,
      ...(props ? { props } : {}),
    };
  }

  private toFinding(f: Finding): Finding {
    return { ...f, rule: this.clip(f.rule), file: this.clip(f.file), text: this.clip(f.text) };
  }

  meta(key: string): string | undefined {
    return (
      this.db.prepare(`SELECT ${t("value")} FROM meta WHERE key = ?`).get(key) as
        { value: string } | undefined
    )?.value;
  }

  setMeta(key: string, value: string): void {
    this.db.prepare("INSERT OR REPLACE INTO meta VALUES (?, ?)").run(key, value);
  }

  transaction<T>(f: () => T): T {
    this.db.exec("BEGIN");
    try {
      const r = f();
      this.db.exec("COMMIT");
      return r;
    } catch (err) {
      this.db.exec("ROLLBACK");
      throw err;
    }
  }

  files(): FileRow[] {
    return this.db.prepare("SELECT * FROM files ORDER BY path").all() as unknown as FileRow[];
  }

  putFile(row: FileRow): void {
    this.db
      .prepare("INSERT OR REPLACE INTO files VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)")
      .run(
        row.path,
        row.module,
        row.language,
        row.sha256,
        row.lines,
        row.loc,
        row.complexity,
        row.errors,
        row.pkg,
        row.deep ?? 0,
        row.long_receivers ?? 0,
      );
  }

  /** Where the graph is incomplete: per-file walk counts plus the last link pass's (meta "gaps"). */
  gaps(): Gaps {
    const f = this.db
      .prepare(
        "SELECT coalesce(sum(deep), 0) AS d, coalesce(sum(long_receivers), 0) AS l FROM files",
      )
      .get() as { d: number; l: number };
    const linked = JSON.parse(this.meta("gaps") ?? "{}") as Partial<Gaps>;
    return {
      ambiguousNames: linked.ambiguousNames ?? 0,
      ambiguousCalls: linked.ambiguousCalls ?? 0,
      deepSubtrees: f.d,
      longReceivers: f.l,
      unresolvedChannels: linked.unresolvedChannels ?? 0,
      unresolvedEntities: linked.unresolvedEntities ?? 0,
      testTargetsDropped: linked.testTargetsDropped ?? 0,
      ruleTagsDropped: linked.ruleTagsDropped ?? 0,
    };
  }

  setModule(path: string, module: string): void {
    this.db.prepare("UPDATE files SET module = ? WHERE path = ?").run(module, path);
  }

  /** Removes a file's own rows (and, with `forget`, the file itself). */
  dropFile(path: string, forget = false): void {
    for (const t of ["nodes", "edges", "refs", "findings"])
      this.db.prepare(`DELETE FROM ${t} WHERE owner = ?`).run(path);
    if (forget) this.db.prepare("DELETE FROM files WHERE path = ?").run(path);
  }

  addNode(n: GraphNode, owner: string | null): void {
    this.insNode.run(
      n.id,
      n.kind,
      n.subkind ?? null,
      n.name,
      n.qualifiedName ?? null,
      n.parent ?? null,
      n.source.file,
      n.source.startLine,
      n.source.endLine,
      n.confidence,
      n.props ? JSON.stringify(n.props) : null,
      owner,
    );
  }

  addEdge(e: GraphEdge, owner: string | null): void {
    this.insEdge.run(
      e.kind,
      e.from,
      e.to,
      e.source.file,
      e.source.startLine,
      e.source.endLine,
      e.confidence,
      e.props ? JSON.stringify(e.props) : null,
      owner,
    );
  }

  addRefs(owner: string, refs: readonly Ref[]): void {
    const st = this.db.prepare("INSERT INTO refs VALUES (?, ?)");
    for (const r of refs) st.run(owner, JSON.stringify(r));
  }

  addFindings(owner: string, findings: readonly Finding[]): void {
    const st = this.db.prepare("INSERT INTO findings VALUES (?, ?, ?, ?, ?, ?)");
    for (const f of findings) st.run(owner, f.rule, f.file, f.startLine, f.endLine, f.text);
  }

  refs(): { file: string; ref: Ref }[] {
    return (
      this.db.prepare("SELECT owner, data FROM refs ORDER BY rowid").all() as {
        owner: string;
        data: string;
      }[]
    ).map((r) => ({ file: r.owner, ref: JSON.parse(r.data) as Ref }));
  }

  /** Symbols with what resolution needs. */
  symbols(): {
    id: string;
    name: string;
    subkind: string;
    parent: string;
    file: string;
    qualifiedName: string;
  }[] {
    return this.db
      .prepare(
        "SELECT id, name, subkind, parent, file, qualified_name AS qualifiedName FROM nodes WHERE kind = 'Symbol' ORDER BY id",
      )
      .all() as never;
  }

  /** Replaces the derived rows (owner NULL): repository-wide nodes and cross-file edges. */
  replaceDerived(nodes: readonly GraphNode[], edges: readonly GraphEdge[]): void {
    this.db.prepare("DELETE FROM nodes WHERE owner IS NULL").run();
    this.db.prepare("DELETE FROM edges WHERE owner IS NULL").run();
    for (const n of nodes) this.addNode(n, null);
    for (const e of edges) this.addEdge(e, null);
  }

  /** Rebuilds the full-text index over node names (words split from camelCase and snake_case). */
  reindex(): void {
    this.db.exec("DELETE FROM nodes_fts");
    const st = this.db.prepare("INSERT INTO nodes_fts VALUES (?, ?, ?, ?, ?)");
    for (const r of this.db.prepare("SELECT id, kind, name, qualified_name FROM nodes").all() as {
      id: string;
      kind: string;
      name: string;
      qualified_name: string | null;
    }[])
      st.run(r.id, r.kind, r.name, words(r.name), r.qualified_name ?? "");
  }

  /** Full-text search over node names: every word of the query must match a word (or word prefix) of a name. */
  search(
    query: string,
    o: { kind?: string; subkinds?: readonly string[]; limit?: number } = {},
  ): GraphNode[] {
    const terms = words(query)
      .split(" ")
      .filter(Boolean)
      .map((t) => `"${t}"*`);
    if (!terms.length) return [];
    const rows = this.db
      .prepare(
        `SELECT ${NODE_COLS("n.")} FROM nodes_fts f JOIN nodes n ON n.id = f.id WHERE nodes_fts MATCH ? ${o.kind ? "AND f.kind = ?" : ""} ${o.subkinds?.length ? `AND n.subkind IN (${o.subkinds.map(() => "?").join(", ")})` : ""} ORDER BY rank, n.id LIMIT ?`,
      )
      .all(
        ...[
          `{name words}: ${terms.join(" ")}`,
          ...(o.kind ? [o.kind] : []),
          ...(o.subkinds ?? []),
          o.limit ?? 50,
        ],
      ) as unknown as NodeRow[];
    return rows.map((r) => this.toNode(r));
  }

  /** Edges into (`to`) or out of (`from`) a node, of one kind, in a stable order, at most `limit`. */
  edgesAt(end: "from" | "to", id: string, kind: string, limit = 10_000): GraphEdge[] {
    const col = end === "from" ? "src" : "dst";
    return (
      this.db
        .prepare(
          `SELECT ${EDGE_COLS} FROM edges WHERE ${col} = ? AND kind = ? ORDER BY src, dst, file, start_line LIMIT ?`,
        )
        .all(id, kind, limit) as unknown as EdgeRow[]
    ).map((r) => this.toEdge(r));
  }

  /** Findings inside a file's line range. */
  findingsIn(file: string, start: number, end: number, limit = 10_000): Finding[] {
    return this.db
      .prepare(
        `SELECT ${FINDING_COLS} FROM findings WHERE file = ? AND start_line >= ? AND start_line <= ? ORDER BY start_line, rule LIMIT ?`,
      )
      .all(file, start, end, limit)
      .map((r) => this.toFinding(r as unknown as Finding));
  }

  node(id: string): GraphNode | undefined {
    const r = this.db.prepare(`SELECT ${NODE_COLS()} FROM nodes WHERE id = ?`).get(id) as
      NodeRow | undefined;
    return r && this.toNode(r);
  }

  nodes(kind?: string): GraphNode[] {
    const rows = kind
      ? this.db.prepare(`SELECT ${NODE_COLS()} FROM nodes WHERE kind = ? ORDER BY id`).all(kind)
      : this.db.prepare(`SELECT ${NODE_COLS()} FROM nodes ORDER BY id`).all();
    return (rows as unknown as NodeRow[]).map((r) => this.toNode(r));
  }

  edges(kind?: string): GraphEdge[] {
    const order = "ORDER BY kind, src, dst, file, start_line";
    const rows = kind
      ? this.db.prepare(`SELECT ${EDGE_COLS} FROM edges WHERE kind = ? ${order}`).all(kind)
      : this.db.prepare(`SELECT ${EDGE_COLS} FROM edges ${order}`).all();
    return (rows as unknown as EdgeRow[]).map((r) => this.toEdge(r));
  }

  findings(): Finding[] {
    return this.db
      .prepare(`SELECT ${FINDING_COLS} FROM findings ORDER BY file, start_line, rule`)
      .all()
      .map((r) => this.toFinding(r as unknown as Finding));
  }

  counts(): { files: number; nodes: number; edges: number; findings: number } {
    const n = (t: string): number =>
      (this.db.prepare(`SELECT count(*) AS c FROM ${t}`).get() as { c: number }).c;
    return { files: n("files"), nodes: n("nodes"), edges: n("edges"), findings: n("findings") };
  }

  /** graph.jsonl: one JSON object per line, nodes then edges then findings, each in a stable order. */
  jsonl(): string {
    const span = (s: Span) => ({ file: s.file, startLine: s.startLine, endLine: s.endLine });
    const lines: string[] = [];
    for (const n of this.nodes())
      lines.push(
        JSON.stringify({
          type: "node",
          id: n.id,
          kind: n.kind,
          ...(n.subkind ? { subkind: n.subkind } : {}),
          name: n.name,
          ...(n.qualifiedName ? { qualifiedName: n.qualifiedName } : {}),
          ...(n.parent ? { parent: n.parent } : {}),
          source: span(n.source),
          confidence: n.confidence,
          ...(n.props ? { props: n.props } : {}),
        }),
      );
    for (const e of this.edges())
      lines.push(
        JSON.stringify({
          type: "edge",
          kind: e.kind,
          from: e.from,
          to: e.to,
          source: span(e.source),
          confidence: e.confidence,
          ...(e.props ? { props: e.props } : {}),
        }),
      );
    for (const f of this.findings()) lines.push(JSON.stringify({ type: "finding", ...f }));
    return lines.length ? `${lines.join("\n")}\n` : "";
  }
}
