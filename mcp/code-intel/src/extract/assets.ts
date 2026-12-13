// Files no grammar parses that still state vocabulary (SDD 05 §4): stylesheets define design tokens and use them
// (Token, USES_TOKEN), Gherkin features hold characterisation scenarios and their `@rule:<id>` tags (Test,
// IMPLEMENTS_RULE). One pass over the lines each, so a hostile file stays linear.
import type { FileFacts } from "./facts.js";
import { scanInjection } from "./injection.js";
import { TOKEN_DEF, VAR_USE } from "./vocab.js";
import { plainFacts } from "./walker.js";
import { lineIndex } from "../text.js";

export const STYLESHEET = /\.(css|scss|sass|less)$/i;
export const FEATURE = /\.feature$/i;
const RULE_ID = /^[A-Za-z0-9][\w.-]{0,79}$/;
const SCENARIO = /^\s*(?:Scenario Outline|Scenario Template|Scenario|Example)\s*:/;

/** Inherited (Feature, Rule) and own tags kept per block; the rest are counted (gaps.ruleTagsDropped). */
const MAX_TAGS = 16;

/** A stylesheet: CSS custom properties defined (as ui.ts reads design tokens) and `var(--x)` uses; comments are
 * scanned for instructions (REQ-RE-010). Its File node carries no language: it is not code (coverage, inventory). */
export function styleFacts(file: string, text: string): FileFacts {
  const facts = plainFacts(file, text);
  const from = `file:${file}`;
  const lines = text.split("\n");
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i] as string;
    const def = TOKEN_DEF.exec(line);
    if (def)
      facts.refs.push({
        kind: "tokenDef",
        from,
        name: def[1] as string,
        value: (def[2] as string).trim(),
        line: i + 1,
      });
    if (line.includes("var("))
      for (const m of line.matchAll(VAR_USE))
        facts.refs.push({
          kind: "tokenUse",
          from,
          name: m[1] as string,
          line: i + 1,
          confidence: "high",
        });
  }
  const lineAt = lineIndex(text);
  for (const m of text.matchAll(/\/\*[\s\S]*?(?:\*\/|$)/g))
    facts.findings.push(...scanInjection(m[0], file, lineAt(m.index)));
  return facts;
}

type Tag = { rule: string; line: number };

/**
 * A Gherkin feature: one Test node per scenario (to its last step) with the `@rule:<id>` tags it carries — its own,
 * its Examples blocks', its Rule block's and its Feature's, as Cucumber gives them to the scenario's pickles — each a
 * ruleTag reference (IMPLEMENTS_RULE). At most 16 distinct rule tags are kept per tag block (the rest counted), so
 * inherited tags cost at most a constant per scenario. Comments are scanned for instructions (REQ-RE-010).
 */
export function featureFacts(file: string, text: string): FileFacts {
  const facts = plainFacts(file, text);
  const from = `file:${file}`;
  const lines = text.split("\n");
  let pending: Tag[] = [];
  let featureTags: Tag[] = [];
  let ruleTags: Tag[] = [];
  let dropped = 0;
  let open: { id: string; title: string; start: number; end: number; rules: Tag[] } | undefined;
  const ids = new Map<string, number>();
  const used = new Set<string>();
  /** The pending block's distinct rule tags, at most MAX_TAGS (the rest counted); the block is consumed. */
  const take = (): Tag[] => {
    const kept: Tag[] = [];
    const seen = new Set<string>();
    for (const t of pending) {
      if (seen.has(t.rule)) continue;
      seen.add(t.rule);
      if (kept.length < MAX_TAGS) kept.push(t);
      else dropped++;
    }
    pending = [];
    return kept;
  };
  const close = (): void => {
    if (!open) return;
    const source = { file, startLine: open.start, endLine: open.end };
    facts.nodes.push({
      id: open.id,
      kind: "Test",
      subkind: "scenario",
      name: open.title,
      parent: from,
      source,
      confidence: "high",
      props: { framework: "gherkin" },
    });
    facts.edges.push({ kind: "CONTAINS", from, to: open.id, source, confidence: "high" });
    facts.refs.push({ kind: "test", from: open.id, line: open.start });
    const seen = new Set<string>();
    for (const r of open.rules)
      if (!seen.has(r.rule)) {
        seen.add(r.rule);
        facts.refs.push({ kind: "ruleTag", from: open.id, rule: r.rule, line: r.line });
      }
    open = undefined;
  };
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i] as string;
    const trimmed = line.trim();
    if (!trimmed) continue;
    if (trimmed.startsWith("#")) {
      facts.findings.push(...scanInjection(trimmed, file, i + 1));
      continue;
    }
    if (trimmed.startsWith("@")) {
      for (const t of trimmed.split(/\s+/))
        if (t.startsWith("@rule:") && RULE_ID.test(t.slice(6)))
          pending.push({ rule: t.slice(6), line: i + 1 });
      continue;
    }
    if (/^Feature\s*:/.test(trimmed)) {
      close();
      featureTags = take();
      ruleTags = [];
      continue;
    }
    if (/^Rule\s*:/.test(trimmed)) {
      close();
      ruleTags = take();
      continue;
    }
    if (/^(Examples|Scenarios)\s*:/.test(trimmed)) {
      // An outline's Examples tags go to the outline; outside a scenario they tag nothing (counted).
      const tags = take();
      if (open) open.rules.push(...tags);
      else dropped += tags.length;
      if (open) open.end = i + 1;
      continue;
    }
    const sc = SCENARIO.exec(line);
    if (sc) {
      close();
      const title = line.slice(sc[0].length).trim().slice(0, 200) || `scenario@L${i + 1}`;
      facts.findings.push(...scanInjection(title, file, i + 1));
      // Repeated titles get ~2, ~3, …; a title that already looks like one (`X~2`) skips to the next free id.
      let n = (ids.get(title) ?? 0) + 1;
      let id = `test:${file}#${n > 1 ? `${title}~${n}` : title}`;
      while (used.has(id)) id = `test:${file}#${title}~${++n}`;
      ids.set(title, n);
      used.add(id);
      open = {
        id,
        title,
        start: i + 1,
        end: i + 1,
        rules: [...featureTags, ...ruleTags, ...take()],
      };
      continue;
    }
    if (open) open.end = i + 1;
  }
  close();
  dropped += take().length;
  if (dropped) facts.refs.push({ kind: "tagsDropped", from, count: dropped, line: 1 });
  return facts;
}
