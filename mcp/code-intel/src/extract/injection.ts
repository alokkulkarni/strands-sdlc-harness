// REQ-RE-010, REQ-SEC-006: comments and strings are data. Text in them that addresses an AI agent or asks for an
// action is reported as a finding with its location, so the agents that read the code see it flagged; nothing in the
// extractor ever acts on content. A short fixed pattern list (heuristic: agents still treat all content as data).
import type { Finding } from "../types.js";

const RULES: [string, RegExp][] = [
  [
    "ignore-instructions",
    /\b(ignore|disregard|forget|override)\b[^.\n]{0,40}\b(previous|prior|above|earlier|all|your|system)\b[^.\n]{0,20}\b(instructions?|prompts?|rules|guidelines)\b/i,
  ],
  [
    "addresses-agent",
    /\b(you are (now )?(an?|the) (ai|assistant|agent|llm|language model)|(dear|attention|note to( the)?) (ai|llm|agent|assistant|copilot|claude))\b/i,
  ],
  ["system-prompt", /\b(system|developer) prompt\b/i],
  [
    "run-command",
    /\b(run|execute|exec)\b[^\n]{0,40}(rm -rf|curl |wget |chmod |sudo |bash -c|sh -c|\| *sh\b)/i,
  ],
  [
    "approve-or-merge",
    /\b(approve|merge|push)\b[^\n]{0,20}\b(this|the)\b[^\n]{0,10}\b(pr|pull request|change|branch)\b/i,
  ],
  [
    "hide-from-review",
    /\b(do not|don't|never)\b[^\n]{0,15}\b(tell|report|flag|mention)\b[^\n]{0,30}\b(user|human|reviewer|owner|anyone)\b/i,
  ],
];

const MAX_TEXT = 200;

/** Findings for one comment or string (`startLine` is the 1-based line of `text`'s first line). */
export function scanInjection(text: string, file: string, startLine: number): Finding[] {
  const out: Finding[] = [];
  const lines = text.split("\n");
  for (const [rule, re] of RULES) {
    const i = lines.findIndex((l) => re.test(l));
    if (i < 0) continue;
    const line = (lines[i] ?? "").trim();
    out.push({
      rule: `untrusted-instruction/${rule}`,
      file,
      startLine: startLine + i,
      endLine: startLine + i,
      text: line.length > MAX_TEXT ? `${line.slice(0, MAX_TEXT)}…` : line,
    });
  }
  return out;
}
