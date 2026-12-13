// The validator's citation sample (SDD 05 §9, REQ-RE-007; M11 test 4). Citations are collected from a node's outputs —
// OKF concepts' `sources` and inline `path:Lx-Ly`, the JSON products' citation strings and {file, startLine, endLine}
// spans — sampled with a recorded seed (every citation behind a number, then at least one per document, then the
// percentage), fetched through cite, and failed mechanically when they cannot be fetched, when a rule's number is
// not in its cited lines, or when a graph-derived citation is not a node or edge of the graph. Whether prose is
// supported is the validator's judgement (citation-check); this is the part a machine can hold to account.
// Outputs are untrusted (agent-written): fail closed (a missing output refuses, no citations fail), paths inside the
// repository with no link on the way, every walk and list counted (rules a, d, e, e2): the scan is token by token.
import { existsSync, lstatSync, readdirSync, readFileSync } from "node:fs";
import { isAbsolute, join } from "node:path";
import { cite, formatCitation, parseCitation } from "./cite.js";
import { GraphStore } from "./graph.js";
import { graphPath } from "./pipeline.js";
import { PRODUCT_BYTES, ProductError } from "./products.js";
import { showsNumber, trimEnd } from "./text.js";
import type { Gaps } from "./types.js";

export interface Cited {
  citation: string;
  /** The claim the citation backs, when the output states it structurally (a rule's condition). */
  claim?: string;
}

export interface CitationReport {
  seed: number;
  percent: number;
  /** Documents with at least one citation. */
  documents: number;
  total: number;
  sampled: { document: string; citation: string; claim?: string; ok: boolean; reason?: string }[];
  /** Sampled citations that fail, plus problems. */
  failed: number;
  /** What fails the sample besides a citation: no citations at all, a document over the cap, outputs too large. */
  problems: string[];
  /** Documents that cite nothing (reported; the validator judges whether they should). */
  uncited: string[];
  /** True when the percentage asked for more than MAX_SAMPLE citations. */
  capped: boolean;
  gaps: Gaps;
  graphIncomplete: boolean;
  skipped: { path: string; reason: string }[];
}

export const MAX_FILES = 5000;
export const MAX_PER_DOCUMENT = 2000;
export const MAX_SAMPLE = 2000;
const MAX_ENTRIES = 20_000;
const MAX_DEPTH = 32;
const MAX_TOTAL_BYTES = 64 * 1024 * 1024;
const MAX_NODES = 200_000;
const MAX_TOKEN = 512;
/** A whole citation: `path/to/file.ext:L12` or `…:L12-L40`. Anchored, on a token at most MAX_TOKEN long. */
const TOKEN = /^[\w@][\w./@-]*\.[A-Za-z0-9]+:L\d+(?:-L\d+)?$/;
const WHOLE = /^[^\s:]+:L\d+(?:-L\d+)?$/;

interface Walk {
  files: string[];
  skipped: CitationReport["skipped"];
  problems: string[];
}

function filesOf(root: string, output: string, w: Walk): void {
  const out = trimEnd(output, "/");
  if (isAbsolute(output) || out.split("/").some((p) => p === ".."))
    throw new Error(`output ${output} is not a relative path inside the repository`);
  // Every component of the output path: a link anywhere on the way refuses, and so does an output that is not there.
  let at = root;
  let shown = "";
  for (const part of out.split("/").filter((p) => p && p !== ".")) {
    at = join(at, part);
    shown = shown ? `${shown}/${part}` : part;
    let st;
    try {
      st = lstatSync(at);
    } catch {
      throw new ProductError(`refused: output ${out} does not exist`);
    }
    if (st.isSymbolicLink()) throw new ProductError(`refused: ${shown} is a symlink`);
  }
  let entries = 0;
  let bytes = 0;
  const visit = (rel: string, depth: number): void => {
    if (w.problems.length) return;
    if (++entries > MAX_ENTRIES || w.files.length >= MAX_FILES || depth > MAX_DEPTH) {
      w.problems.push(
        `${out} is too large to sample (over ${MAX_ENTRIES} entries, ${MAX_FILES} documents or depth ${MAX_DEPTH}): split the node's outputs`,
      );
      return;
    }
    const st = lstatSync(join(root, rel));
    if (st.isSymbolicLink()) return void w.skipped.push({ path: rel, reason: "symlink" });
    if (st.isDirectory()) {
      for (const e of readdirSync(join(root, rel)).sort()) visit(`${rel}/${e}`, depth + 1);
      return;
    }
    if (!/\.(md|json)$/.test(rel)) return;
    if (st.size > PRODUCT_BYTES)
      return void w.skipped.push({ path: rel, reason: `over ${PRODUCT_BYTES} bytes` });
    if ((bytes += st.size) > MAX_TOTAL_BYTES) {
      w.problems.push(
        `${out} holds over ${MAX_TOTAL_BYTES} bytes of documents: split the node's outputs`,
      );
      return;
    }
    w.files.push(rel);
  };
  visit(out, 0);
}

/** Inline citations, token by token (linear in the text). */
function inline(body: string): string[] {
  const out: string[] = [];
  for (const raw of body.split(/[\s()[\]{}<>"'`,;|*]+/)) {
    // A token too long to be a citation is skipped before anything scans it (B1: no work on unbounded tokens).
    if (raw.length > MAX_TOKEN + 64) continue;
    const t = trimEnd(raw, ".:");
    if (t.length <= MAX_TOKEN && t.includes(":L") && TOKEN.test(t)) out.push(t);
  }
  return out;
}

function fromMarkdown(text: string): Cited[] {
  const out: Cited[] = [];
  const fm = /^---\n([\s\S]*?)\n---\n?/.exec(text.slice(0, 64 * 1024));
  const body = fm ? text.slice(fm[0].length) : text;
  if (fm) {
    const lines = (fm[1] as string).split("\n");
    const at = lines.findIndex((l) => /^sources:/.test(l));
    if (at >= 0) {
      const one = /^sources:\s*\[(.*)\]\s*$/.exec(lines[at] as string);
      const items: string[] = [];
      if (one) items.push(...(one[1] as string).split(","));
      else
        for (let i = at + 1; i < lines.length && /^\s+-\s/.test(lines[i] as string); i++)
          items.push((lines[i] as string).replace(/^\s+-\s*/, ""));
      for (const raw of items) {
        const c = raw.trim().replace(/^["']|["']$/g, "");
        if (c.length <= MAX_TOKEN && WHOLE.test(c)) out.push({ citation: c });
      }
    }
  }
  for (const c of inline(body)) out.push({ citation: c });
  return out;
}

function fromJson(data: unknown): Cited[] {
  const out: Cited[] = [];
  let seen = 0;
  const walk = (v: unknown, claim: string | undefined, depth: number): void => {
    if (++seen > MAX_NODES || depth > 64) return;
    if (typeof v === "string") {
      if (v.length <= MAX_TOKEN && WHOLE.test(v))
        out.push({ citation: v, ...(claim ? { claim } : {}) });
      return;
    }
    if (Array.isArray(v)) {
      for (const x of v) walk(x, claim, depth + 1);
      return;
    }
    if (!v || typeof v !== "object") return;
    const o = v as Record<string, unknown>;
    if (
      typeof o["file"] === "string" &&
      Number.isInteger(o["startLine"]) &&
      Number.isInteger(o["endLine"])
    )
      out.push({
        citation: formatCitation({
          file: o["file"],
          start: o["startLine"] as number,
          end: o["endLine"] as number,
        }),
      });
    // A rule's sources back its condition (the rule register).
    const own =
      typeof o["condition"] === "string" && Array.isArray(o["sources"])
        ? (o["condition"] as string).slice(0, 2000)
        : claim;
    for (const [k, x] of Object.entries(o))
      if (k !== "file") walk(x, k === "sources" ? own : claim, depth + 1);
  };
  walk(data, undefined, 0);
  return out;
}

/** Every document under the outputs, with its citations in order (at most MAX_PER_DOCUMENT each). */
export function collectCitations(
  root: string,
  outputs: readonly string[],
): {
  documents: { path: string; citations: Cited[] }[];
  skipped: CitationReport["skipped"];
  problems: string[];
} {
  const w: Walk = { files: [], skipped: [], problems: [] };
  for (const o of outputs) filesOf(root, o, w);
  const paths = [...new Set(w.files)].sort();
  const documents = paths.map((path) => {
    const text = readFileSync(join(root, path), "utf8");
    let citations: Cited[];
    if (path.endsWith(".md")) citations = fromMarkdown(text);
    else
      try {
        citations = fromJson(JSON.parse(text));
      } catch {
        w.skipped.push({ path, reason: "not valid JSON" });
        citations = [];
      }
    if (citations.length > MAX_PER_DOCUMENT) {
      w.problems.push(`${path} has more than ${MAX_PER_DOCUMENT} citations: split it`);
      citations = citations.slice(0, MAX_PER_DOCUMENT);
    }
    return { path, citations };
  });
  return { documents, skipped: w.skipped, problems: w.problems };
}

/** mulberry32: a small seeded generator, so a sample can be drawn again from its seed. */
function random(seed: number): () => number {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

const NUMBER = /\d+(?:\.\d+)?/g;

export function checkCitations(
  root: string,
  outputs: readonly string[],
  o: { percent: number; seed: number },
): CitationReport {
  const { documents, skipped, problems } = collectCitations(root, outputs);
  const all = documents.flatMap((d, di) =>
    d.citations.map((c) => ({ ...c, document: d.path, di })),
  );
  if (all.length === 0 && problems.length === 0)
    problems.push(`no citations in ${outputs.join(", ")}`);
  const rand = random(o.seed);
  const chosen = new Set<number>();
  all.forEach((c, i) => c.claim && /\d/.test(c.claim) && chosen.add(i));
  if (chosen.size > MAX_SAMPLE)
    problems.push(
      `${chosen.size} citations back numbers: more than ${MAX_SAMPLE} to check; split the node's outputs`,
    );
  const byDoc = documents.map((): number[] => []);
  all.forEach((c, i) => byDoc[c.di]?.push(i));
  for (const idx of byDoc)
    if (idx.length && !idx.some((i) => chosen.has(i)))
      chosen.add(idx[Math.floor(rand() * idx.length)] as number);
  const wanted = Math.ceil((all.length * o.percent) / 100);
  const target = Math.min(wanted, Math.max(MAX_SAMPLE, 0));
  // A partial Fisher–Yates draw over the rest: linear in the citations.
  const rest = all.map((_, i) => i).filter((i) => !chosen.has(i));
  for (let n = rest.length; chosen.size < target && n > 0; n--) {
    const k = Math.floor(rand() * n);
    chosen.add(rest[k] as number);
    rest[k] = rest[n - 1] as number;
  }

  const store = existsSync(graphPath(root))
    ? new GraphStore(graphPath(root), { readOnly: true })
    : undefined;
  let spans: Set<string> | undefined;
  const graphSpans = (): Set<string> => {
    if (!spans) {
      spans = new Set();
      for (const n of store?.nodes() ?? [])
        spans.add(`${n.source.file}:${n.source.startLine}:${n.source.endLine}`);
      for (const e of store?.edges() ?? [])
        spans.add(`${e.source.file}:${e.source.startLine}:${e.source.endLine}`);
    }
    return spans;
  };
  // Checked whole unless it is too large to check; then it fails, and the first MAX_SAMPLE show what else fails.
  const picks = [...chosen].sort((a, b) => a - b);
  if (chosen.size > MAX_SAMPLE * 4)
    problems.push(
      `the sample needs ${chosen.size} citations: more than ${MAX_SAMPLE * 4} to check; split the node's outputs`,
    );
  const sampled = (chosen.size > MAX_SAMPLE * 4 ? picks.slice(0, MAX_SAMPLE) : picks).map((i) => {
    const c = all[i] as (typeof all)[number];
    const row = {
      document: c.document,
      citation: c.citation,
      ...(c.claim ? { claim: c.claim } : {}),
    };
    let text: string;
    try {
      text = cite(root, parseCitation(c.citation)).text;
    } catch (err) {
      return { ...row, ok: false, reason: (err as Error).message };
    }
    const missing = (c.claim?.match(NUMBER) ?? []).slice(0, 20).find((n) => !showsNumber(text, n));
    if (missing !== undefined)
      return { ...row, ok: false, reason: `does not show ${missing} (claimed: ${c.claim})` };
    const graphDerived =
      c.document.startsWith(".harness/re/deps/") && !c.document.endsWith("libraries.json");
    if (graphDerived) {
      const p = parseCitation(c.citation);
      if (!graphSpans().has(`${p.file}:${p.start}:${p.end}`))
        return { ...row, ok: false, reason: "is not a node or edge of the code graph" };
    }
    return { ...row, ok: true };
  });
  const gaps: Gaps = store?.gaps() ?? {
    ambiguousNames: 0,
    ambiguousCalls: 0,
    deepSubtrees: 0,
    longReceivers: 0,
    unresolvedChannels: 0,
    unresolvedEntities: 0,
    testTargetsDropped: 0,
    ruleTagsDropped: 0,
  };
  store?.close();
  return {
    seed: o.seed,
    percent: o.percent,
    documents: documents.filter((d) => d.citations.length).length,
    total: all.length,
    sampled,
    failed: sampled.filter((s) => !s.ok).length + problems.length,
    problems,
    uncited: documents.filter((d) => !d.citations.length).map((d) => d.path),
    capped: wanted > target,
    gaps,
    graphIncomplete: Object.values(gaps).some((n) => n > 0),
    skipped,
  };
}
