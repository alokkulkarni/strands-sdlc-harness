// Business rules (SDD 05 §6, REQ-RE-004). Deterministic halves only: rule candidates from the graph's recorded sites,
// grouped so the same rule with a different value is an inconsistency candidate; the agent-written register validated
// (schema, unique ids, sources fetchable and showing the condition's numbers, inconsistencies recorded, sme-confirmed
// only as the SMEs' B4 review confirmed it); the status moves made from verdicts, never by an agent: `review`
// (extracted → reviewed, from the critic's passing verdict on the rules node) and `confirm` (reviewed → sme-confirmed,
// from the SMEs' passing review on B4, bound to the register they reviewed). Everything read is bounded (rule e2).
import { validateSchema } from "@sdlc-harness/core";
import { cite, parseCitation, type Citation } from "./cite.js";
import { GraphStore } from "./graph.js";
import { extract, graphPath, RE_DIR } from "./pipeline.js";
import { readProduct, writeProduct } from "./products.js";
import { showsNumber } from "./text.js";
import type { Gaps } from "./types.js";

export interface RuleCandidate {
  id: string;
  kind: "comparison" | "validation" | "calculation" | "constant";
  field: string;
  op?: string;
  value: string;
  citation: string;
  symbol: string;
  module: string;
}

export interface Inconsistency {
  /** The rule's shape with its value as `#`: `amount > #`. */
  shape: string;
  values: string[];
  candidates: string[];
}

export interface Candidates {
  schemaVersion: 1;
  candidates: RuleCandidate[];
  inconsistencies: Inconsistency[];
  /** Candidates past MAX_CANDIDATES that were left out. */
  truncated: number;
  gaps: Gaps;
}

export interface Rule {
  id: string;
  name: string;
  domain: string;
  condition: string;
  action: string;
  sources: string[];
  confidence: string;
  status: string;
  confirmedBy?: string;
  confirmedAt?: string;
  /** How the confirmation was given when it was not a GitHub approval: the PR author's own "Approved" (lite). */
  via?: string;
  inconsistency?: { with?: string[]; difference?: string };
  [k: string]: unknown;
}

export interface Register {
  schemaVersion: 1;
  repo: string;
  extractedAt: string;
  rules: Rule[];
  [k: string]: unknown;
}

/** The SMEs' passing B4 review: who, when, and the rules in the register they reviewed (at the reviewed commit). */
export interface Confirmation {
  by: string;
  at: string;
  reviewed: Rule[];
  /** "lite-author-approval" when the B4 approval is the PR author's own "Approved" (lite, owner decision 23). */
  via?: string;
}

export const REGISTER = "rules/register.json";
export const MAX_CANDIDATES = 20_000;
export const MAX_RULES = 5000;
const MAX_SOURCES = 20;
/** `cite` calls per validation (each reads git): past this the register is refused as too large to check. */
const MAX_CITES = 5000;
const MAX_VALUE = 200;
const MAX_GROUP = 50;
const MAX_NUMBERS = 20;

/** Candidates from an up-to-date graph (an incremental extract first). */
export async function ruleCandidates(root: string): Promise<Candidates> {
  await extract(root);
  const store = new GraphStore(graphPath(root), { readOnly: true });
  try {
    const moduleOf = new Map(store.files().map((f) => [f.path, f.module]));
    const all = store
      .refs()
      .flatMap(({ file, ref }) => (ref.kind === "rule" ? [{ file, ref }] : []))
      .sort((a, b) => a.file.localeCompare(b.file) || a.ref.line - b.ref.line);
    const sites = all.slice(0, MAX_CANDIDATES);
    const candidates: RuleCandidate[] = sites.map(({ file, ref }, i) => ({
      id: `RC-${String(i + 1).padStart(3, "0")}`,
      kind: ref.rule,
      field: ref.field,
      ...(ref.rule === "constant" ? { op: "=" } : ref.op ? { op: ref.op } : {}),
      value: ref.value.length > MAX_VALUE ? `${ref.value.slice(0, MAX_VALUE)}…` : ref.value,
      citation: `${file}:L${ref.line}`,
      symbol: ref.from,
      module: moduleOf.get(file) ?? "module:.",
    }));
    const groups = new Map<string, RuleCandidate[]>();
    for (const c of candidates) {
      // Same-named constants and ordered thresholds (`amount > 10000` vs `amount > 5000`) are one rule written twice;
      // equality checks against different values are states (`kind == "error"`, `kind == "loading"`), not duplicates.
      const ordered = c.op === "<" || c.op === "<=" || c.op === ">" || c.op === ">=";
      const shape =
        c.kind === "constant"
          ? `${c.field} = #`
          : ordered
            ? `${c.field.toLowerCase()} ${c.op} #`
            : "";
      if (!shape) continue;
      const g = groups.get(shape) ?? [];
      g.push(c);
      groups.set(shape, g);
    }
    const inconsistencies = [...groups]
      .map(([shape, cs]) => ({
        shape,
        values: [...new Set(cs.map((c) => c.value))].sort().slice(0, MAX_GROUP),
        candidates: cs.slice(0, MAX_GROUP).map((c) => c.id),
      }))
      .filter((g) => g.values.length > 1)
      .sort((a, b) => a.shape.localeCompare(b.shape));
    return {
      schemaVersion: 1,
      candidates,
      inconsistencies,
      truncated: all.length - sites.length,
      gaps: store.gaps(),
    };
  } finally {
    store.close();
  }
}

/** `harness re rules candidates`: writes .harness/re/rules/candidates.json. */
export async function runRuleCandidates(root: string): Promise<Candidates> {
  const c = await ruleCandidates(root);
  writeProduct(root, "rules/candidates.json", `${JSON.stringify(c, null, 2)}\n`);
  return c;
}

/** The agent-written register (untrusted: no links, at most 4 MB, JSON). */
export function readRegister(root: string): Register {
  return readProduct(
    root,
    REGISTER,
    `no rule register at ${RE_DIR}/${REGISTER}: rules-extractor writes it`,
  ) as Register;
}

const norm = (who: string): string => who.replace(/^@/, "").toLowerCase();

/** Every distinct number in a rule's condition (as written: 10000, 0.025), at most MAX_NUMBERS. */
const numbers = (s: string): string[] =>
  [...new Set([...s.slice(0, 2000).matchAll(/\d+(?:\.\d+)?/g)].map((m) => m[0]))].slice(
    0,
    MAX_NUMBERS,
  );

/** Problems with one rule source: unfetchable, or not showing the condition's numbers. */
export function sourceProblem(root: string, source: string, condition: string): string | undefined {
  let text: string;
  try {
    text = cite(root, parseCitation(source)).text;
  } catch (err) {
    return `${source}: ${(err as Error).message}`;
  }
  const missing = numbers(condition).find((n) => !showsNumber(text, n));
  return missing === undefined
    ? undefined
    : `${source} does not show ${missing} (the condition's number)`;
}

/** A rule without the fields the status moves set, for comparing a rule with the one the SMEs reviewed. */
const content = (r: Rule): string =>
  JSON.stringify(r, (k, v: unknown) =>
    k === "status" || k === "confirmedBy" || k === "confirmedAt" || k === "via" ? undefined : v,
  );

/**
 * Problems with the register's sme-confirmed rows (the M04 carry): each needs confirmedBy among the base branch's SMEs
 * and confirmedAt, the passing B4 review with the same reviewer and time, and the same content as in the register the
 * SMEs reviewed. Used by `rules validate`, `gate verify` and coverage.
 */
export function smeProblems(
  rules: readonly Rule[],
  o: {
    smes?: readonly string[];
    noSmes?: string;
    confirmation?: Confirmation;
    noConfirmation?: string;
  },
): string[] {
  const out: string[] = [];
  const reviewed = new Map((o.confirmation?.reviewed ?? []).map((r) => [r?.id, r]));
  for (const r of rules) {
    if (r?.status !== "sme-confirmed") continue;
    if (!r.confirmedBy || !r.confirmedAt)
      out.push(
        `${r.id}: sme-confirmed without confirmedBy and confirmedAt (set by harness re rules confirm from the SME review)`,
      );
    else if (!o.smes)
      out.push(
        `${r.id}: cannot check confirmedBy: ${o.noSmes ?? "no active change to read the base branch's SMEs from"}`,
      );
    else if (!o.smes.some((s) => norm(s) === norm(r.confirmedBy as string)))
      out.push(
        `${r.id}: confirmedBy ${r.confirmedBy} is not an SME on the base branch (${o.smes.join(", ")})`,
      );
    else if (!o.confirmation)
      out.push(
        `${r.id}: sme-confirmed without a passing SME review on B4 (${o.noConfirmation ?? "no passing sme-rule-confirmation verdict on B4"})`,
      );
    else if (norm(r.confirmedBy) !== norm(o.confirmation.by) || r.confirmedAt !== o.confirmation.at)
      out.push(
        `${r.id}: confirmedBy and confirmedAt are not the B4 review's (${o.confirmation.by}, ${o.confirmation.at})`,
      );
    // how it was confirmed is the review's, both ways: a row cannot drop (or claim) the lite self-approval
    else if ((r.via ?? "") !== (o.confirmation.via ?? ""))
      out.push(
        `${r.id}: via ${r.via ?? "none"} is not the B4 review's (${o.confirmation.via ?? "a GitHub approval"})`,
      );
    else {
      const was = reviewed.get(r.id);
      if (was && was.status !== "reviewed" && was.status !== "sme-confirmed")
        out.push(
          `${r.id}: was ${String(was.status)}, not reviewed, in the register the SMEs reviewed`,
        );
      else if (!was || content(was) !== content(r))
        out.push(`${r.id}: changed since the SMEs' review, or not in the register they reviewed`);
    }
  }
  return out;
}

/** Whether one rule counts as sme-confirmed (coverage). */
export const covered = (r: Rule, confirmation: Confirmation | undefined): boolean =>
  !!confirmation &&
  smeProblems([r], { smes: [confirmation.by], confirmation }).length === 0 &&
  r?.status === "sme-confirmed";

export function validateRegister(
  root: string,
  candidates: Candidates | readonly [],
  o: {
    smes?: readonly string[];
    noSmes?: string;
    confirmation?: Confirmation;
    noConfirmation?: string;
  },
): { ok: boolean; rules: number; smeConfirmed: number; problems: string[] } {
  const reg = readRegister(root);
  const count = Array.isArray(reg?.rules) ? reg.rules.length : 0;
  if (count > MAX_RULES)
    return {
      ok: false,
      rules: count,
      smeConfirmed: 0,
      problems: [`the register has ${count} rules: at most ${MAX_RULES} are checked`],
    };
  const schema = validateSchema("rule-register", reg);
  if (!schema.ok)
    return {
      ok: false,
      rules: 0,
      smeConfirmed: 0,
      problems: schema.issues.map((i) => `${i.rule}: ${i.path} ${i.message}`),
    };
  const problems: string[] = [];
  const seen = new Set<string>();
  for (const r of reg.rules) {
    if (seen.has(r.id)) problems.push(`${r.id}: duplicate id`);
    seen.add(r.id);
  }
  let cites = 0;
  const parsed = new Map<string, Citation | undefined>();
  const parse = (s: string): Citation | undefined => {
    if (!parsed.has(s)) {
      try {
        parsed.set(s, parseCitation(s));
      } catch {
        parsed.set(s, undefined);
      }
    }
    return parsed.get(s);
  };
  for (const r of reg.rules) {
    if (r.sources.length > MAX_SOURCES) {
      problems.push(`${r.id}: ${r.sources.length} sources: at most ${MAX_SOURCES} per rule`);
      continue;
    }
    for (const s of r.sources) {
      if (++cites > MAX_CITES) {
        problems.push(`the register cites more than ${MAX_CITES} sources: too many to check`);
        return { ok: false, rules: reg.rules.length, smeConfirmed: 0, problems };
      }
      const p = sourceProblem(root, s, r.condition);
      if (p) problems.push(`${r.id}: ${p}`);
    }
  }
  problems.push(...smeProblems(reg.rules, o));
  // A duplicate with difference the candidates found must be recorded on the rules that cite it: sites indexed by
  // file, so the check is linear in rules × sources plus the sites of the files they cite.
  const groups = "inconsistencies" in candidates ? candidates.inconsistencies : [];
  const byId = new Map(
    ("candidates" in candidates ? candidates.candidates : []).map((c) => [c.id, c]),
  );
  const sitesByFile = new Map<string, { line: number; group: number }[]>();
  groups.forEach((g, gi) => {
    for (const id of g.candidates) {
      const at = byId.get(id) ? parse((byId.get(id) as RuleCandidate).citation) : undefined;
      if (!at) continue;
      const list = sitesByFile.get(at.file) ?? [];
      list.push({ line: at.start, group: gi });
      sitesByFile.set(at.file, list);
    }
  });
  const covering = groups.map(() => new Set<Rule>());
  for (const r of reg.rules)
    for (const s of r.sources) {
      const c = parse(s);
      if (!c) continue;
      for (const site of sitesByFile.get(c.file) ?? [])
        if (site.line >= c.start && site.line <= c.end) covering[site.group]?.add(r);
    }
  groups.forEach((g, gi) => {
    const rs = [...(covering[gi] ?? [])];
    if (rs.length && !rs.some((r) => r.inconsistency))
      problems.push(
        `duplicate with difference not flagged: ${g.shape} (${g.values.join(", ")}) in ${[...new Set(rs.map((r) => r.id))].join(", ")} — record an inconsistency`,
      );
  });
  return {
    ok: problems.length === 0,
    rules: reg.rules.length,
    smeConfirmed: reg.rules.filter((r) => r.status === "sme-confirmed").length,
    problems,
  };
}

/** Marks every `extracted` rule `reviewed`: the critic's passing verdict on the rules node (never an agent's own say). */
export function reviewRules(reg: Register): { register: Register; reviewed: string[] } {
  const reviewed: string[] = [];
  const rules = reg.rules.map((r) => {
    if (r.status !== "extracted") return r;
    reviewed.push(r.id);
    return { ...r, status: "reviewed" };
  });
  return { register: { ...reg, rules }, reviewed };
}

/** Marks every `reviewed` rule sme-confirmed by the SME whose review passed B4 (never the agent's own judgement). */
export function confirmRules(
  reg: Register,
  by: { by: string; at: string; via?: string },
): { register: Register; confirmed: string[] } {
  const confirmed: string[] = [];
  const rules = reg.rules.map((r) => {
    if (r.status !== "reviewed") return r;
    confirmed.push(r.id);
    return {
      ...r,
      status: "sme-confirmed",
      confirmedBy: by.by,
      confirmedAt: by.at,
      ...(by.via ? { via: by.via } : {}),
    };
  });
  return { register: { ...reg, rules }, confirmed };
}
