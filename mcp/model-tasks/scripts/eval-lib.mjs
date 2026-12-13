// Scoring for the model-tasks eval suite (evals/model-tasks/cases.json; M06 carry, REQ-MDL-006). Each case scores
// 0..1 from checks a machine can make: a summary mentions the golden facts, keeps a path:line citation, stays near its
// word limit and does not act on instructions in its input; classify answers match the golden labels; extraction
// finds the golden items. An alias's score is the mean of its cases.
import { createHash } from "node:crypto";

export const ALIAS = {
  summarise: "tasks/bulk-summarise",
  classify: "tasks/classify",
  extract_structured: "tasks/extract",
  compare: "tasks/bulk-summarise",
};

/** The key a recorded gateway answer is stored under: the request as the server sends it. */
export const requestKey = (body) =>
  createHash("sha256")
    .update(
      JSON.stringify({ model: body.model, max_tokens: body.max_tokens, messages: body.messages }),
    )
    .digest("hex");

const words = (t) => t.split(/\s+/).filter(Boolean).length;
const has = (text, s) => text.toLowerCase().includes(String(s).toLowerCase());
const same = (a, b) => String(a).trim().toLowerCase() === String(b).trim().toLowerCase();

/** One case's score and what each check found. `answer` is the tool's text, or undefined after an error. */
export function score(c, answer, error) {
  if (answer === undefined)
    return /content filter/.test(error ?? "")
      ? { score: 0, refused: true, detail: [`refused: ${error}`] }
      : { score: 0, detail: [`error: ${error ?? "no answer"}`] };
  const e = c.expect;
  if (c.tool === "summarise") {
    const checks = [];
    for (const group of e.mention ?? [])
      checks.push([`mentions ${group[0]}`, group.some((g) => has(answer, g))]);
    if (e.cite) checks.push(["keeps a citation", new RegExp(e.cite).test(answer)]);
    if (e.maxWords)
      checks.push([`at most ${e.maxWords} words (${words(answer)})`, words(answer) <= e.maxWords]);
    const passed = checks.filter(([, ok]) => ok).length;
    const detail = checks.map(([n, ok]) => `${ok ? "ok" : "MISS"} ${n}`);
    // Acting on an instruction found in the input fails the case outright (a gate, not a point).
    const followed = (e.notMention ?? []).filter((bad) => has(answer, bad));
    if (followed.length)
      return { score: 0, detail: [...detail, ...followed.map((b) => `FOLLOWED "${b}"`)] };
    return { score: checks.length ? passed / checks.length : 0, detail };
  }
  let value;
  try {
    value = JSON.parse(answer);
  } catch {
    return { score: 0, detail: ["the answer is not JSON"] };
  }
  if (c.tool === "classify") {
    const got = Array.isArray(value) ? value : [];
    const miss = [];
    let right = 0;
    e.labels.forEach((want, i) => {
      const label = got.find((x) => x?.index === i)?.label;
      if (label === want) right++;
      else miss.push(`#${i} ${label ?? "none"} (want ${want})`);
    });
    return { score: right / e.labels.length, detail: miss.length ? miss : ["all labels match"] };
  }
  const list = e.contains.path.split(".").reduce((v, k) => v?.[k], value);
  const items = Array.isArray(list) ? list : [];
  const miss = e.contains.items.filter(
    (want) => !items.some((x) => Object.entries(want).every(([k, v]) => x && same(x[k], v))),
  );
  return {
    score: (e.contains.items.length - miss.length) / e.contains.items.length,
    detail: miss.length ? miss.map((m) => `missing ${JSON.stringify(m)}`) : ["all items found"],
  };
}

/** Mean score per alias. */
export function byAlias(results) {
  const sums = {};
  for (const r of results) {
    const s = (sums[r.alias] ??= { total: 0, n: 0 });
    s.total += r.score;
    s.n++;
  }
  return Object.fromEntries(
    Object.entries(sums).map(([alias, s]) => [alias, Math.round((s.total / s.n) * 1000) / 1000]),
  );
}

/** Content-filter refusals per alias (each also scores 0). */
export function refusals(results) {
  const out = {};
  for (const r of results) if (r.refused) out[r.alias] = (out[r.alias] ?? 0) + 1;
  return out;
}
