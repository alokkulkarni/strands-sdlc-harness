// M11 test 5 (REQ-RE-004, SDD 05 §6): rule candidates found deterministically (seeded rules in a Java + TS fixture),
// a duplicate with a different threshold flagged as an inconsistency, the register validated against
// rule-register.schema.json, its sources fetchable and supporting their numbers, sme-confirmed rows only with an SME
// (the M04 carry). The register is agent-written, so it is read as untrusted input (size cap, schema, no links).
import { join } from "node:path";
import { beforeAll, describe, expect, it } from "vitest";
import { extract } from "../src/pipeline.js";
import {
  confirmRules,
  readRegister,
  ruleCandidates,
  runRuleCandidates,
  sourceProblem,
  validateRegister,
} from "../src/rules.js";
import { FIXTURES, put, scratch } from "./helpers.js";

const J = "svc/src/main/java/com/acme/pay/Payments.java";
const T = "web/src/limits.ts";
let dir = "";
beforeAll(async () => {
  dir = scratch(join(FIXTURES, "rules"), { git: true });
  await extract(dir);
});

const rule = (o: Record<string, unknown>) => ({
  id: "BR-PAY-001",
  name: "Large payments need approval",
  domain: "payments",
  condition: "the amount is over 10000",
  action: "the payment needs approval",
  sources: [`${J}:L7`],
  confidence: "high",
  status: "extracted",
  ...o,
});
const register = (rules: unknown[]) => ({
  schemaVersion: 1,
  repo: "pay",
  extractedAt: "2026-11-01T00:00:00Z",
  rules,
});

describe("rule candidates", () => {
  it("finds comparisons, validations, calculations and constants, each cited", async () => {
    const c = await runRuleCandidates(dir);
    expect(
      c.candidates.map(
        (x) => `${x.id} ${x.kind} ${x.field} ${x.op ?? ""} ${x.value} ${x.citation}`,
      ),
    ).toEqual([
      `RC-001 constant FEE_RATE = 0.025 ${J}:L4`,
      `RC-002 comparison amount > 10000 ${J}:L7`,
      `RC-003 validation age < 18 ${J}:L14`,
      `RC-004 comparison amount > 5000 ${T}:L2`,
      `RC-005 comparison weight >= 20 ${T}:L6`,
      `RC-006 calculation weight * 1.5 ${T}:L7`,
    ]);
    expect(c.candidates[1]).toMatchObject({
      symbol: "symbol:svc/src/main/java/com/acme/pay/Payments.java#Payments.needsApproval",
      module: "module:svc",
    });
  });

  it("flags the same rule with a different value as an inconsistency (duplicate with difference)", async () => {
    const c = await runRuleCandidates(dir);
    expect(c.inconsistencies).toEqual([
      { shape: "amount > #", values: ["10000", "5000"], candidates: ["RC-002", "RC-004"] },
    ]);
    expect(c.gaps).toMatchObject({ ambiguousNames: 0 });
  });
});

describe("what is not a rule or an inconsistency (the done-when fixtures)", () => {
  it("skips serialVersionUID; equality checks against different values are states, not a duplicate with difference", async () => {
    const d = scratch(join(FIXTURES, "rules"), { git: true });
    put(
      d,
      "svc/src/main/java/com/acme/pay/PayError.java",
      "package com.acme.pay;\n\nclass PayError extends RuntimeException {\n  private static final long serialVersionUID = 1L;\n}\n",
    );
    put(
      d,
      "web/src/state.ts",
      'export function label(kind: string): string {\n  if (kind === "loading") return "…";\n  if (kind === "error") return "!";\n  return "";\n}\n',
    );
    const c = await ruleCandidates(d);
    expect(c.candidates.map((x) => `${x.kind} ${x.field} ${x.op} ${x.value}`)).not.toContain(
      "constant serialVersionUID = 1L",
    );
    expect(c.candidates.map((x) => `${x.field} ${x.op} ${x.value}`)).toEqual(
      expect.arrayContaining(['kind == "loading"', 'kind == "error"']),
    );
    expect(c.inconsistencies.map((g) => g.shape)).toEqual(["amount > #"]);
  });

  it("a number in a condition is matched whole: 100 is not in 100.5", () => {
    const d = scratch(join(FIXTURES, "rules"));
    put(d, "web/src/fee.ts", "export const fee = (x: number): number => x * 100.5;\n");
    expect(sourceProblem(d, "web/src/fee.ts:L1", "multiplied by 100")).toBe(
      "web/src/fee.ts:L1 does not show 100 (the condition's number)",
    );
    expect(sourceProblem(d, "web/src/fee.ts:L1", "multiplied by 100.5")).toBeUndefined();
  });
});

describe("the rule register", () => {
  const smes = ["@sme"];

  it("validates against rule-register.schema.json with fetchable, supporting sources", async () => {
    put(
      dir,
      ".harness/re/rules/register.json",
      JSON.stringify(
        register([
          rule({ inconsistency: { with: ["BR-PAY-002"], difference: "web uses 5000" } }),
          rule({
            id: "BR-PAY-002",
            condition: "the amount is over 5000",
            sources: [`${T}:L2`],
            inconsistency: { with: ["BR-PAY-001"], difference: "svc uses 10000" },
          }),
        ]),
      ),
    );
    const v = validateRegister(dir, await ruleCandidates(dir), { smes });
    expect(v).toMatchObject({ ok: true, rules: 2, problems: [] });
  });

  it("refuses a schema error, an unfetchable or unsupported source and an unflagged duplicate with difference", async () => {
    put(
      dir,
      ".harness/re/rules/register.json",
      JSON.stringify(
        register([
          rule({}),
          rule({ id: "BR-PAY-002", condition: "the amount is over 5000", sources: [`${T}:L2`] }),
          rule({ id: "BR-PAY-003", condition: "the amount is over 20000" }),
          rule({ id: "BR-PAY-004", sources: [`${J}:L99`] }),
          rule({ id: "bad id" }),
        ]),
      ),
    );
    const v = validateRegister(dir, await ruleCandidates(dir), { smes });
    expect(v.ok).toBe(false);
    expect(v.problems).toEqual([
      'schema: /rules/4/id must match pattern "^BR-[A-Z0-9]+-[0-9]{3,}$" (pattern="^BR-[A-Z0-9]+-[0-9]{3,}$")',
    ]);
    put(
      dir,
      ".harness/re/rules/register.json",
      JSON.stringify(
        register([
          rule({}),
          rule({ id: "BR-PAY-002", condition: "the amount is over 5000", sources: [`${T}:L2`] }),
          rule({ id: "BR-PAY-003", condition: "the amount is over 20000" }),
          rule({ id: "BR-PAY-004", sources: [`${J}:L99`] }),
          rule({ id: "BR-PAY-003" }),
        ]),
      ),
    );
    expect(validateRegister(dir, await ruleCandidates(dir), { smes }).problems).toEqual([
      "BR-PAY-003: duplicate id",
      `BR-PAY-003: ${J}:L7 does not show 20000 (the condition's number)`,
      `BR-PAY-004: ${J}:L99: refused: ${J} has 22 lines, the citation ends at 99`,
      "duplicate with difference not flagged: amount > # (10000, 5000) in BR-PAY-001, BR-PAY-002, BR-PAY-003 — record an inconsistency",
    ]);
  });

  it("sme-confirmed only with an SME and a date (the M04 carry); confirm sets them from the verdict", async () => {
    put(
      dir,
      ".harness/re/rules/register.json",
      JSON.stringify(
        register([
          rule({ status: "sme-confirmed" }),
          rule({
            id: "BR-PAY-009",
            status: "sme-confirmed",
            confirmedBy: "@mallory",
            confirmedAt: "2026-11-01T00:00:00Z",
          }),
        ]),
      ),
    );
    expect(validateRegister(dir, [], { smes }).problems).toEqual([
      "BR-PAY-001: sme-confirmed without confirmedBy and confirmedAt (set by harness re rules confirm from the SME review)",
      "BR-PAY-009: confirmedBy @mallory is not an SME on the base branch (@sme)",
    ]);
    const reg = register([
      rule({ status: "reviewed" }),
      rule({ id: "BR-PAY-002", status: "extracted", sources: [`${T}:L2`] }),
    ]);
    const confirmed = confirmRules(reg as never, { by: "@sme", at: "2026-11-02T10:00:00Z" });
    expect(confirmed.confirmed).toEqual(["BR-PAY-001"]);
    expect(
      confirmed.register.rules.map((r) => `${r.id} ${r.status} ${r.confirmedBy ?? ""}`),
    ).toEqual(["BR-PAY-001 sme-confirmed @sme", "BR-PAY-002 extracted "]);
  });

  it("reads the agent-written register as untrusted: absent, too large, not JSON, through a link", async () => {
    const d = scratch(join(FIXTURES, "rules"));
    expect(() => readRegister(d)).toThrow(
      "no rule register at .harness/re/rules/register.json: rules-extractor writes it",
    );
    put(d, ".harness/re/rules/register.json", "{ nope");
    expect(() => readRegister(d)).toThrow(".harness/re/rules/register.json is not valid JSON");
    put(d, ".harness/re/rules/register.json", `{"pad":"${"x".repeat(4 * 1024 * 1024)}"}`);
    expect(() => readRegister(d)).toThrow(/is over 4194304 bytes/);
  });
});
