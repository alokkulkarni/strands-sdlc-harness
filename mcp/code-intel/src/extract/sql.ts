// A small deterministic SQL scanner (SDD 05 §3 names sqlglot; no Python, see the spike): tables read and written by a
// statement, and the tables and columns a CREATE TABLE defines. Best effort by design: FROM/JOIN/USING read,
// INSERT INTO/UPDATE/DELETE FROM/MERGE INTO/TRUNCATE/REPLACE INTO write; CTE names and subqueries are not tables.
// Linear in the input: sticky regexes at positions, one comment pass, an unclosed CREATE TABLE ends the scan.
import { lineIndex } from "../text.js";

export interface TableUse {
  op: "READS" | "WRITES";
  table: string;
  /** 0-based line offset of the table name within the scanned text. */
  line: number;
}

export interface TableDef {
  table: string;
  columns: { name: string; line: number }[];
  line: number;
  endLine: number;
}

const START = /^\s*(select|insert|update|delete|merge|with|replace|truncate|create)\b/i;

/** Does a string look like a SQL statement (so a string literal is scanned)? */
export const looksLikeSql = (s: string): boolean =>
  START.test(s) && /\b(from|into|update|table|set|values|join)\b/i.test(s);

// A [bracketed] name is bounded to one line of 128 characters (the longest identifier the dialects allow): unbounded,
// an unclosed [ made every scan position run to the end of the file.
const IDENT = String.raw`(?:"[^"]+"|\x60[^\x60]+\x60|\[[^\]\n]{1,128}\]|[A-Za-z_][\w$]*)`;
const NAME = new RegExp(String.raw`^${IDENT}(?:\s*\.\s*${IDENT})*`);
/** NAME at a position (sticky), without copying the text's tail for every match. */
const NAME_AT = new RegExp(String.raw`\s*(${IDENT}(?:\s*\.\s*${IDENT})*)`, "y");
const RESERVED = new Set(
  "select lateral unnest only where on using set values default as join inner left right full cross outer natural group order limit union table into from dual".split(
    " ",
  ),
);

/** Comments and string contents blanked out in one pass (so `'--'` is a string, not a comment), newlines kept. */
function stripComments(sql: string): string {
  // An unclosed comment or string runs to the end (one match, not one scan per opening).
  return sql.replace(/\/\*[\s\S]*?(?:\*\/|$)|--[^\n]*|'(?:[^']|'')*(?:'|$)/g, (c) =>
    c.replace(/[^\n]/g, " "),
  );
}

/** index → 0-based line (lineIndex is 1-based). */
function lines(text: string): (index: number) => number {
  const at = lineIndex(text);
  return (index) => at(index) - 1;
}

const normal = (name: string): string =>
  name
    .split(".")
    .map((p) => p.trim().replace(/^["`[]|["`\]]$/g, ""))
    .join(".")
    .toLowerCase();

/** The table name right after `index`, unless it is a subquery, a placeholder or a keyword. */
function nameAfter(
  text: string,
  index: number,
): { name: string; at: number; end: number } | undefined {
  NAME_AT.lastIndex = index;
  const m = NAME_AT.exec(text);
  if (!m) return undefined;
  const raw = m[1] as string;
  const name = normal(raw);
  if (RESERVED.has(name) || name.includes("{")) return undefined;
  const end = index + m[0].length;
  return { name, at: end - raw.length, end };
}

/** `, b` after a FROM table (with an optional alias), at a position (sticky). */
const COMMA_TAIL = /\s*(?:(?:as\s+)?[A-Za-z_]\w*\s*)?,\s*/iy;
/** `(` right after a CREATE TABLE name (only whitespace between), at a position (sticky). */
const OPEN_PAREN = /\s*\(/y;

export function scanSql(sql: string): TableUse[] {
  const text = stripComments(sql);
  const lineAt = lines(text);
  const ctes = new Set(
    [
      ...text.matchAll(
        new RegExp(String.raw`(?:\bwith|,)\s*(?:recursive\s+)?(${IDENT})\s+as\s*\(`, "gi"),
      ),
    ].map((m) => normal(m[1] as string)),
  );
  const uses: TableUse[] = [];
  const add = (op: TableUse["op"], index: number): number | undefined => {
    const n = nameAfter(text, index);
    if (!n || ctes.has(n.name)) return undefined;
    uses.push({ op, table: n.name, line: lineAt(n.at) });
    return n.end;
  };
  const writes =
    /\b(insert\s+(?:ignore\s+)?into|replace\s+into|merge\s+into|delete\s+from|truncate(?:\s+table)?|(?<!for\s)update(?!\s+set\b))\s/gi;
  const written = new Set<number>();
  for (const m of text.matchAll(writes)) {
    add("WRITES", m.index + m[0].length);
    if (/^delete/i.test(m[0])) written.add(m.index + m[0].search(/from/i));
  }
  const merge = text.search(/\bmerge\b/i); // USING reads only in a MERGE (computed once)
  for (const m of text.matchAll(/\b(from|join|using)\s/gi)) {
    const kw = m.index;
    if (written.has(kw)) continue; // DELETE FROM t writes t
    if (/^using/i.test(m[0]) && (merge < 0 || merge > kw)) continue;
    let at = add("READS", kw + m[0].length);
    // FROM a, b: a comma list after FROM.
    while (at !== undefined && /^from/i.test(m[0])) {
      COMMA_TAIL.lastIndex = at;
      const tail = COMMA_TAIL.exec(text);
      if (!tail) break;
      at = add("READS", at + tail[0].length);
    }
  }
  return uses;
}

/** CREATE TABLE statements: the table and its columns, with 0-based line offsets. */
export function scanDdl(sql: string): TableDef[] {
  const text = stripComments(sql);
  const lineAt = lines(text);
  const defs: TableDef[] = [];
  const re = new RegExp(
    String.raw`\bcreate\s+(?:(?:global\s+|local\s+)?(?:temporary|temp)\s+)?table\s+(?:if\s+not\s+exists\s+)?`,
    "gi",
  );
  for (let m = re.exec(text); m; m = re.exec(text)) {
    const n = nameAfter(text, m.index + m[0].length);
    if (!n) continue;
    OPEN_PAREN.lastIndex = n.end;
    if (!OPEN_PAREN.exec(text)) continue; // CREATE TABLE … AS SELECT
    const open = OPEN_PAREN.lastIndex - 1;
    let depth = 0;
    let close = -1;
    const parts: { from: number; to: number }[] = [];
    let from = open + 1;
    for (let i = open; i < text.length; i++) {
      const c = text[i];
      if (c === "(") depth++;
      else if (c === ")" && --depth === 0) {
        close = i;
        parts.push({ from, to: i });
        break;
      } else if (c === "," && depth === 1) {
        parts.push({ from, to: i });
        from = i + 1;
      }
    }
    if (close < 0) break; // unclosed: nothing after it can close either
    re.lastIndex = close + 1; // resume after the column list
    const columns: TableDef["columns"] = [];
    for (const p of parts) {
      const body = text.slice(p.from, p.to);
      const ws = (/^\s*/.exec(body) as RegExpExecArray)[0].length;
      const col = NAME.exec(body.slice(ws))?.[0];
      if (!col || /^(constraint|primary|foreign|unique|check|index|key|exclude)$/i.test(col))
        continue;
      columns.push({ name: normal(col), line: lineAt(p.from + ws) });
    }
    defs.push({ table: n.name, columns, line: lineAt(m.index), endLine: lineAt(close) });
  }
  return defs;
}
