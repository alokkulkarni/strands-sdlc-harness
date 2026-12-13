// ORM mappings into the graph's Table and Column nodes (SDD 05 §3 "JPA entities", "EF Core models"; RE-3), with no edge
// kind beyond SDD 05 §4's: an entity's table is the Table node (props.orm names the entity), and the code that
// reaches the table through the ORM — a Spring Data repository, an EF Core DbContext's DbSet — READS and WRITES it.
//
// Table names (integrator-decided, RE-3): an explicit @Table / [Table] / ToTable literal (high); else EF's DbSet
// property name (medium); else the class name — when DDL in the repository defines exactly one of `accountholder` and
// `account_holder` (Spring Boot's naming), that one (high), otherwise the JPA default, the class name (medium). Names
// are lowercased like SQL table names (sql.ts), so a mapped table and its DDL are one node.
import type { Ref } from "./extract/facts.js";
import type { LinkSymbol } from "./link.js";
import type { Confidence, GraphEdge, Span } from "./types.js";

export interface OrmMapping {
  framework: "jpa" | "ef";
  /** The entity class's symbol id (absent for a join table). */
  entity?: string;
  file: string;
  line: number;
  endLine: number;
  confidence: Confidence;
}

type Where = { file: string; line: number };
type OrmRef = Extract<Ref, { kind: "entity" | "ormSet" | "ormTable" }>;

export interface OrmContext {
  resolveClass(name: string, file: string): { s: LinkSymbol; c: Confidence } | undefined;
  byId: Map<string, LinkSymbol>;
  tables: Map<string, { def?: Where & { endLine: number }; first: Where; orm?: OrmMapping }>;
  columns: Map<
    string,
    {
      table: string;
      name: string;
      file: string;
      line: number;
      confidence?: Confidence;
      joins?: string;
    }
  >;
  gaps: { unresolvedEntities: number };
  edge(kind: GraphEdge["kind"], from: string, to: string, source: Span, c: Confidence): void;
  before(a: Where, b: Where): boolean;
}

const lower = (a: Confidence, b: Confidence): Confidence =>
  a === "low" || b === "low" ? "low" : a === "medium" || b === "medium" ? "medium" : "high";

/** `AccountHolder` → `account_holder`: an underscore before an upper-case letter between lower-case ones (Spring). */
export function snakeCase(name: string): string {
  let out = "";
  for (let i = 0; i < name.length; i++) {
    const c = name[i] as string;
    const p = name[i - 1];
    const n = name[i + 1];
    if (p && n && /[a-z]/.test(p) && /[A-Z]/.test(c) && /[a-z]/.test(n)) out += "_";
    out += c;
  }
  return out.toLowerCase();
}

export function linkOrm(refs: { file: string; ref: OrmRef }[], ctx: OrmContext): void {
  const { tables, columns, gaps } = ctx;
  const entities = new Map<string, { file: string; ref: Extract<OrmRef, { kind: "entity" }> }>();
  const explicit = new Map<string, Where & { table: string }>();
  /** Entities whose ToTable names a table that is not a literal: no default stands in for it (counted once). */
  const unnamed = new Set<string>();
  const setNames = new Map<string, Where & { set: string }>();
  const uses: {
    file: string;
    line: number;
    from: string;
    entity?: string;
    set?: string;
    /** How the entity's name resolved (low when only unique in the repository). */
    c: Confidence;
  }[] = [];
  for (const { file, ref } of refs)
    if (ref.kind === "entity" && !entities.has(ref.from)) entities.set(ref.from, { file, ref });
  for (const { file, ref } of refs) {
    if (ref.kind === "ormTable") {
      const r = ctx.resolveClass(ref.entity, file);
      if (!ref.table || !r) {
        gaps.unresolvedEntities++;
        if (r) unnamed.add(r.s.id);
        continue;
      }
      const prev = explicit.get(r.s.id);
      if (!prev || ctx.before({ file, line: ref.line }, prev))
        explicit.set(r.s.id, { file, line: ref.line, table: ref.table });
    } else if (ref.kind === "ormSet") {
      const r = ctx.resolveClass(ref.entity, file);
      const sym = r?.s.id;
      if (ref.orm === "jpa" && (!sym || !entities.has(sym))) {
        gaps.unresolvedEntities++;
        continue;
      }
      if (sym && ref.set) {
        const prev = setNames.get(sym);
        if (!prev || ctx.before({ file, line: ref.line }, prev))
          setNames.set(sym, { file, line: ref.line, set: ref.set });
      }
      uses.push({
        file,
        line: ref.line,
        from: ref.from,
        ...(sym ? { entity: sym } : {}),
        ...(ref.set ? { set: ref.set } : {}),
        c: r?.c ?? "medium",
      });
    }
  }

  const defined = (name: string): boolean => tables.get(name)?.def !== undefined;
  /** A class-name default: the DDL-defined one of the plain and snake_case names, else the plain name. */
  const byName = (name: string): { name: string; c: Confidence } => {
    const plain = name.toLowerCase();
    const snake = snakeCase(name);
    if (defined(plain) !== defined(snake))
      return { name: defined(plain) ? plain : snake, c: "high" };
    return { name: plain, c: defined(plain) ? "high" : "medium" };
  };
  const tableOf = new Map<string, { name: string; c: Confidence } | null>();
  const resolveTable = (sym: string): { name: string; c: Confidence } | null => {
    const known = tableOf.get(sym);
    if (known !== undefined) return known;
    const e = entities.get(sym)?.ref;
    const ex = e?.table ?? explicit.get(sym)?.table;
    let t: { name: string; c: Confidence } | null;
    if (ex) t = { name: ex.toLowerCase(), c: "high" };
    else if (e?.unresolved || unnamed.has(sym)) t = null;
    else if ((!e || e.orm === "ef") && setNames.has(sym))
      t = { name: (setNames.get(sym) as { set: string }).set.toLowerCase(), c: "medium" };
    else {
      const name = e?.entityName ?? e?.name ?? ctx.byId.get(sym)?.name;
      t = name ? byName(name) : null;
    }
    tableOf.set(sym, t);
    return t;
  };
  const map = (name: string, m: OrmMapping): void => {
    const t = tables.get(name);
    const here = { file: m.file, line: m.line };
    if (!t) tables.set(name, { first: here, orm: m });
    else if (!t.orm || ctx.before(here, t.orm)) {
      t.orm = m;
      if (ctx.before(here, t.first)) t.first = here;
    }
  };

  for (const [sym, { file, ref }] of entities) {
    gaps.unresolvedEntities += ref.dropped ?? 0;
    const t = resolveTable(sym);
    if (!t) {
      if (!unnamed.has(sym)) gaps.unresolvedEntities++;
      continue;
    }
    map(t.name, {
      framework: ref.orm,
      entity: sym,
      file,
      line: ref.line,
      endLine: ref.endLine,
      confidence: t.c,
    });
    const ddlColumns = (n: string): boolean => {
      const c = columns.get(`column:${t.name}.${n}`);
      return c !== undefined && c.confidence === undefined;
    };
    for (const col of ref.columns) {
      let name = col.name.toLowerCase();
      if (!col.explicit && !ddlColumns(name) && ddlColumns(snakeCase(col.name)))
        name = snakeCase(col.name);
      const id = `column:${t.name}.${name}`;
      const prev = columns.get(id);
      if (prev && (prev.confidence === undefined || !ctx.before({ file, line: col.line }, prev)))
        continue;
      columns.set(id, {
        table: t.name,
        name,
        file,
        line: col.line,
        confidence: col.explicit || ddlColumns(name) ? "high" : "medium",
        ...(col.joins ? { joins: col.joins } : {}),
      });
    }
    for (const j of ref.joinTables)
      map(j.name.toLowerCase(), {
        framework: ref.orm,
        file,
        line: j.line,
        endLine: j.line,
        confidence: "high",
      });
  }
  for (const u of uses) {
    const t = u.entity
      ? resolveTable(u.entity)
      : u.set
        ? { name: u.set.toLowerCase(), c: "medium" as const }
        : null;
    if (!t) continue; // counted where the entity's table failed to resolve
    const c = lower(u.c, "medium");
    if (!u.entity || !entities.has(u.entity))
      // an EF entity known only from its DbSet: the table is mapped where the set is declared
      map(t.name, {
        framework: "ef",
        ...(u.entity ? { entity: u.entity } : {}),
        file: u.file,
        line: u.line,
        endLine: u.line,
        confidence: lower(t.c, u.c),
      });
    const at = { file: u.file, startLine: u.line, endLine: u.line };
    ctx.edge("READS", u.from, `table:${t.name}`, at, c);
    ctx.edge("WRITES", u.from, `table:${t.name}`, at, c);
  }
}
