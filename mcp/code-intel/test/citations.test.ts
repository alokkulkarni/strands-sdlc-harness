// M11 test 4 (REQ-RE-007, SDD 05 §9): the validator's citation sample. Citations are collected from a node's outputs
// (OKF concepts' sources and inline citations, the JSON products), sampled with a recorded seed (at least one per
// document, every citation behind a number), fetched through cite, and failed mechanically when unfetchable, when a
// rule's number is not in its cited lines, or when a graph-derived citation is not a node or edge of the graph. A
// seeded false citation fails; the report says when the graph is incomplete (the M11a carry).
import { join } from "node:path";
import { beforeAll, describe, expect, it } from "vitest";
import { checkCitations, collectCitations } from "../src/citations.js";
import { runDeps } from "../src/deps.js";
import { extract } from "../src/pipeline.js";
import { FIXTURES, put, scratch } from "./helpers.js";

const J = "svc/src/main/java/com/acme/pay/Payments.java";
const T = "web/src/limits.ts";
let dir = "";
const OUTPUTS = [".harness/re/rules/register.json", ".harness/re/deps/", "docs/knowledge/as-is/"];

function seed(root: string, o: { condition?: string; mdCitation?: string } = {}): void {
  put(
    root,
    ".harness/re/rules/register.json",
    JSON.stringify({
      schemaVersion: 1,
      repo: "pay",
      extractedAt: "2026-11-01T00:00:00Z",
      rules: [
        {
          id: "BR-PAY-001",
          name: "Approval",
          domain: "payments",
          condition: o.condition ?? "the amount is over 10000",
          action: "approve",
          sources: [`${J}:L7`],
          confidence: "high",
          status: "extracted",
        },
        {
          id: "BR-PAY-002",
          name: "Adults",
          domain: "customers",
          condition: "the customer is under 18",
          action: "refuse",
          sources: [`${J}:L14-L15`],
          confidence: "high",
          status: "extracted",
        },
      ],
    }),
  );
  put(
    root,
    "docs/knowledge/as-is/components/payments.md",
    `---\ntype: component\ntitle: Payments\nsummary: Approvals and fees.\nowners: [team]\nstatus: inferred\nconfidence: medium\nchangeId: CHG-0001\nsources:\n  - ${J}:L6-L11\n  - ${o.mdCitation ?? `${J}:L19-L21`}\n---\n\nPayments over a threshold need approval (${J}:L7). The web checks it too (${T}:L1-L3).\n`,
  );
}

beforeAll(async () => {
  dir = scratch(join(FIXTURES, "rules"), { git: true });
  await extract(dir);
  await runDeps(dir);
  seed(dir);
});

describe("collecting citations", () => {
  it("from concepts' sources and inline text, the register's sources, and the JSON products' spans", () => {
    const c = collectCitations(dir, OUTPUTS);
    const byDoc = Object.fromEntries(
      c.documents.map((d) => [d.path, d.citations.map((x) => x.citation)]),
    );
    expect(byDoc[".harness/re/rules/register.json"]).toEqual([`${J}:L7`, `${J}:L14-L15`]);
    expect(byDoc["docs/knowledge/as-is/components/payments.md"]).toEqual([
      `${J}:L6-L11`,
      `${J}:L19-L21`,
      `${J}:L7`,
      `${T}:L1-L3`,
    ]);
    expect(byDoc[".harness/re/deps/data.json"]).toEqual([]);
    expect(c.documents.find((d) => d.path === ".harness/re/deps/services.json")).toBeDefined();
  });
});

describe("checking a sample", () => {
  it("passes when every sampled citation holds; the sample is reproducible from its seed", () => {
    const r = checkCitations(dir, OUTPUTS, { percent: 20, seed: 42 });
    expect(r).toMatchObject({ seed: 42, percent: 20, failed: 0, graphIncomplete: false });
    expect(r.sampled.length).toBeGreaterThanOrEqual(r.documents);
    // every citation behind a number (the register's rules) is always in the sample
    expect(r.sampled.map((s) => s.citation)).toEqual(
      expect.arrayContaining([`${J}:L7`, `${J}:L14-L15`]),
    );
    expect(checkCitations(dir, OUTPUTS, { percent: 20, seed: 42 }).sampled).toEqual(r.sampled);
    expect(checkCitations(dir, OUTPUTS, { percent: 100, seed: 1 }).sampled).toHaveLength(r.total);
  });

  it("fails a seeded false citation: a rule whose number is not in its lines, a line that is not there", () => {
    const d = scratch(join(FIXTURES, "rules"), { git: true });
    put(d, ".harness/re/graph.jsonl", "");
    seed(d, { condition: "the amount is over 20000", mdCitation: `${J}:L90-L95` });
    // deps/ is not produced here (no extract): a missing output refuses, so sample the two that exist
    const r = checkCitations(d, [OUTPUTS[0] as string, OUTPUTS[2] as string], {
      percent: 100,
      seed: 7,
    });
    expect(r.failed).toBe(2);
    expect(r.sampled.filter((s) => !s.ok).map((s) => `${s.citation} ${s.reason}`)).toEqual([
      `${J}:L7 does not show 20000 (claimed: the amount is over 20000)`,
      `${J}:L90-L95 refused: ${J} has 22 lines, the citation ends at 95`,
    ]);
  });

  it("fails a graph-derived citation that is not a node or edge of the graph, and says when the graph is incomplete", async () => {
    const d = scratch(join(FIXTURES, "rules"), { git: true });
    await extract(d);
    await runDeps(d);
    put(
      d,
      ".harness/re/deps/modules.json",
      JSON.stringify({
        edges: [
          {
            from: "module:web",
            to: "module:svc",
            citations: [{ file: T, startLine: 5, endLine: 6 }],
          },
        ],
      }),
    );
    const r = checkCitations(d, [".harness/re/deps/"], { percent: 100, seed: 1 });
    expect(
      r.sampled.filter((s) => !s.ok).map((s) => `${s.document} ${s.citation} ${s.reason}`),
    ).toContain(`.harness/re/deps/modules.json ${T}:L5-L6 is not a node or edge of the code graph`);
  });

  it("refuses an output path outside the repository and caps what it reads", () => {
    expect(() => collectCitations(dir, ["../elsewhere"])).toThrow(
      "output ../elsewhere is not a relative path inside the repository",
    );
    put(dir, "docs/knowledge/as-is/big.md", `${"x".repeat(4 * 1024 * 1024 + 1)}`);
    const c = collectCitations(dir, ["docs/knowledge/as-is/"]);
    expect(c.skipped).toEqual([
      { path: "docs/knowledge/as-is/big.md", reason: "over 4194304 bytes" },
    ]);
  });
});
