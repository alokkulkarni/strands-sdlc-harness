// coverage.json (REQ-RE-009, SDD 05 §9): how much of the code the OKF bundle cites (files and lines), how many rules
// are sme-confirmed (only rows the SMEs' B4 review covers; the rest are reported as claimed), how many screens were
// captured, how many sme-confirmed rules the re-checked legacy characterisation run covers (M12a; without one it says
// why, never 0). Missing products
// say what produces them.
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { parseCitation } from "./cite.js";
import { collectCitations } from "./citations.js";
import { GraphStore } from "./graph.js";
import { languageOf } from "./grammars.js";
import { extract, graphPath } from "./pipeline.js";
import { GENERATED_REASON, HARNESS_PATHS, listPaths, readCandidate } from "./repo.js";
import { plainFile, readProduct, writeProduct } from "./products.js";
import { covered, type Confirmation, type Rule } from "./rules.js";
import { RE_DIR } from "./pipeline.js";
import type { Gaps } from "./types.js";

type Share = { total: number; percent: number };
export interface Coverage {
  files: Share & { cited: number };
  lines: Share & { cited: number };
  /** `claimed`: rows that say sme-confirmed; `smeConfirmed`: those the SMEs' B4 review covers. */
  rules:
    | (Share & {
        smeConfirmed: number;
        claimed: number;
        /** Of smeConfirmed: confirmed by the PR author's own "Approved" (lite, owner decision 23). */
        liteAuthorApproved: number;
      })
    | { available: false; produceWith: string };
  screens: (Share & { captured: number }) | { available: false; produceWith: string };
  /** Of the sme-confirmed rules, those a passed `@rule:` scenario of the re-checked legacy run covers (M12a). */
  characterisation:
    | { total: number; covered: number; percent: number; node: string; head: string }
    | { available: false; note: string };
  /** The harness's own generated files (the GENERATED header, under the paths the harness writes): not analysed, a
   * row of their own; those in a code language are counted in the totals, uncited (`inTotals`). */
  generated: { files: number; lines: number; inTotals: number; paths: string[] };
  /** Citations not counted because cite would refuse them as written (a range from line 0, or past the file's end). */
  clamped: { count: number; citations: string[] };
  gaps: Gaps;
}

const pct = (n: number, d: number): number => (d ? Math.round((n / d) * 1000) / 10 : 0);
const MAX_LISTED = 50;

/** The generated files under the harness's paths, with their line counts and whether they are code. */
function generatedFiles(root: string): { path: string; lines: number; code: boolean }[] {
  const out: { path: string; lines: number; code: boolean }[] = [];
  for (const path of listPaths(root)) {
    if (!HARNESS_PATHS.test(path)) continue;
    const c = readCandidate(root, path);
    if (!("reason" in c) || c.reason !== GENERATED_REASON) continue;
    // readCandidate checked it: a plain file within the size cap
    const text = readFileSync(join(root, path), "utf8");
    const lines = text.split("\n").length - (text.endsWith("\n") ? 1 : 0);
    out.push({ path, lines, code: languageOf(path) !== undefined });
  }
  return out;
}

/** The characterisation row from the caller's run: a share, or why there is none (never an invented 0). */
function characterisationShare(
  c:
    | { confirmed: number; covered: number; node: string; head: string }
    | { unavailable: string }
    | undefined,
): Coverage["characterisation"] {
  if (c === undefined)
    return {
      available: false,
      note: "no characterisation run given (harness re coverage reads the active change's)",
    };
  if ("unavailable" in c) return { available: false, note: c.unavailable };
  return {
    total: c.confirmed,
    covered: c.covered,
    percent: pct(c.covered, c.confirmed),
    node: c.node,
    head: c.head,
  };
}

/** `harness re coverage`: brings the graph up to date, then writes .harness/re/coverage.json. */
export async function runCoverage(
  root: string,
  bundle = "docs/knowledge",
  o: {
    confirmation?: Confirmation;
    /** The caller's re-checked legacy characterisation run (the CLI's `characterise` module), or why there is none. */
    characterisation?:
      { confirmed: number; covered: number; node: string; head: string } | { unavailable: string };
  } = {},
): Promise<Coverage> {
  await extract(root);
  const store = new GraphStore(graphPath(root), { readOnly: true });
  try {
    const code = new Map(
      store
        .files()
        .filter((f) => f.language)
        .map((f) => [f.path, f.lines]),
    );
    const ranges = new Map<string, [number, number][]>();
    const clamped = new Set<string>();
    let docs: ReturnType<typeof collectCitations>["documents"] = [];
    try {
      docs = collectCitations(root, [bundle]).documents;
    } catch (err) {
      if (!/does not exist$/.test((err as Error).message)) throw err;
      docs = []; // no bundle yet: nothing cited
    }
    for (const d of docs)
      for (const c of d.citations) {
        let p;
        try {
          p = parseCitation(c.citation);
        } catch {
          continue;
        }
        const lines = code.get(p.file);
        if (lines === undefined) continue;
        // Only what cite accepts as written counts (m6): a range from line 0 or past the end is reported, not clamped.
        if (p.start < 1 || p.end > lines || p.end < p.start) {
          clamped.add(c.citation);
          continue;
        }
        const list = ranges.get(p.file) ?? [];
        list.push([p.start, p.end]);
        ranges.set(p.file, list);
      }
    let citedLines = 0;
    for (const list of ranges.values()) {
      list.sort((a, b) => a[0] - b[0]);
      let end = 0;
      for (const [s, e] of list) {
        if (e <= end) continue;
        citedLines += e - Math.max(s, end + 1) + 1;
        end = e;
      }
    }
    const generated = generatedFiles(root);
    const inTotals = generated.filter((g) => g.code && !code.has(g.path));
    const totalFiles = code.size + inTotals.length;
    const totalLines =
      [...code.values()].reduce((a, b) => a + b, 0) + inTotals.reduce((a, g) => a + g.lines, 0);
    const reg = readProduct(root, "rules/register.json") as { rules?: Rule[] } | undefined;
    const rules = Array.isArray(reg?.rules) ? reg.rules : undefined;
    const ui = readProduct(root, "ui/screens.json") as
      { screens?: { screenshot?: unknown }[] } | undefined;
    const screens = Array.isArray(ui?.screens) ? ui.screens : undefined;
    const captured = (screens ?? []).filter((s) => {
      const p = s?.screenshot;
      return (
        typeof p === "string" &&
        /^screenshots\/[a-z0-9-]{1,80}\.png$/.test(p) &&
        plainFile(root, `${RE_DIR}/ui/${p}`)
      );
    }).length;
    const confirmedRules = (rules ?? []).filter((r) => covered(r, o.confirmation)).length;
    const coverage: Coverage = {
      files: { total: totalFiles, cited: ranges.size, percent: pct(ranges.size, totalFiles) },
      lines: { total: totalLines, cited: citedLines, percent: pct(citedLines, totalLines) },
      rules: rules
        ? {
            total: rules.length,
            smeConfirmed: confirmedRules,
            liteAuthorApproved: (rules ?? []).filter(
              (r) => covered(r, o.confirmation) && r?.via === "lite-author-approval",
            ).length,
            claimed: rules.filter((r) => r?.status === "sme-confirmed").length,
            percent: pct(confirmedRules, rules.length),
          }
        : { available: false, produceWith: "rules-extractor (harness re rules candidates)" },
      screens: screens
        ? { total: screens.length, captured, percent: pct(captured, screens.length) }
        : { available: false, produceWith: "ui-reverse-engineer (harness re ui inventory)" },
      characterisation: characterisationShare(o.characterisation),
      generated: {
        files: generated.length,
        lines: generated.reduce((a, g) => a + g.lines, 0),
        inTotals: inTotals.length,
        paths: generated.map((g) => g.path).slice(0, MAX_LISTED),
      },
      clamped: { count: clamped.size, citations: [...clamped].sort().slice(0, MAX_LISTED) },
      gaps: store.gaps(),
    };
    writeProduct(root, "coverage.json", `${JSON.stringify(coverage, null, 2)}\n`);
    return coverage;
  } finally {
    store.close();
  }
}
