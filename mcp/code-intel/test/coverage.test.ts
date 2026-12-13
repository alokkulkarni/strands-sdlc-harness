// REQ-RE-009 (SDD 05 §9): coverage.json — share of code (files and lines) cited by the OKF bundle, of rules
// sme-confirmed, of screens captured; characterisation coverage is not measured until M12 and says so.
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { runCoverage } from "../src/coverage.js";
import { extract } from "../src/pipeline.js";
import { FIXTURES, put, scratch } from "./helpers.js";

const J = "svc/src/main/java/com/acme/pay/Payments.java";
const T = "web/src/limits.ts";

describe("coverage", () => {
  it("files and lines cited by the bundle, rules confirmed, screens captured", async () => {
    const d = scratch(join(FIXTURES, "rules"), { git: true });
    await extract(d);
    put(
      d,
      "docs/knowledge/as-is/components/payments.md",
      `---\ntype: component\ntitle: P\nsources:\n  - ${J}:L6-L11\n  - ${J}:L19-L21\n---\n\nSee ${J}:L7 and ${T}:L1-L3.\n`,
    );
    put(
      d,
      ".harness/re/rules/register.json",
      JSON.stringify({
        schemaVersion: 1,
        repo: "p",
        extractedAt: "2026-11-01T00:00:00Z",
        rules: [
          {
            id: "BR-PAY-001",
            name: "a",
            domain: "d",
            condition: "c",
            action: "a",
            sources: [`${J}:L7`],
            confidence: "high",
            status: "sme-confirmed",
            confirmedBy: "@sme",
            confirmedAt: "2026-11-01T00:00:00Z",
          },
          {
            id: "BR-PAY-002",
            name: "b",
            domain: "d",
            condition: "c",
            action: "a",
            sources: [`${J}:L14`],
            confidence: "high",
            status: "extracted",
          },
        ],
      }),
    );
    put(
      d,
      ".harness/re/ui/screens.json",
      JSON.stringify({
        screens: [
          { id: "a", screenshot: "screenshots/a.png" },
          { id: "b", screenshot: "screenshots/b.png" },
        ],
      }),
    );
    put(d, ".harness/re/ui/screenshots/a.png", "png");
    const reviewed = JSON.parse(
      readFileSync(join(d, ".harness/re/rules/register.json"), "utf8"),
    ).rules;
    const c = await runCoverage(d, "docs/knowledge", {
      confirmation: { by: "@sme", at: "2026-11-01T00:00:00Z", reviewed },
    });
    expect(c).toMatchObject({
      files: { total: 2, cited: 2, percent: 100 },
      lines: { total: 32, cited: 12, percent: 37.5 },
      rules: { total: 2, smeConfirmed: 1, percent: 50 },
      screens: { total: 2, captured: 1, percent: 50 },
      characterisation: { available: false },
      gaps: { ambiguousNames: 0 },
    });
    expect(JSON.parse(readFileSync(join(d, ".harness/re/coverage.json"), "utf8"))).toEqual(c);
  });

  it("takes characterisation coverage from the caller's re-checked legacy run (M12a)", async () => {
    const d = scratch(join(FIXTURES, "rules"), { git: true });
    await extract(d);
    const c = await runCoverage(d, "docs/knowledge", {
      characterisation: {
        confirmed: 4,
        covered: 3,
        node: "N12-characterise",
        head: "a".repeat(40),
      },
    });
    expect(c.characterisation).toEqual({
      total: 4,
      covered: 3,
      percent: 75,
      node: "N12-characterise",
      head: "a".repeat(40),
    });
    const none = await runCoverage(d, "docs/knowledge", {
      characterisation: { unavailable: "no passing legacy run" },
    });
    expect(none.characterisation).toEqual({ available: false, note: "no passing legacy run" });
  });

  it("without a bundle, register or UI inventory, says what is missing instead of inventing zeros", async () => {
    const d = scratch(join(FIXTURES, "rules"), { git: true });
    await extract(d);
    const c = await runCoverage(d);
    expect(c.rules).toEqual({
      available: false,
      produceWith: "rules-extractor (harness re rules candidates)",
    });
    expect(c.screens).toEqual({
      available: false,
      produceWith: "ui-reverse-engineer (harness re ui inventory)",
    });
    expect(c.files).toMatchObject({ total: 2, cited: 0, percent: 0 });
    expect(existsSync(join(d, ".harness/re/coverage.json"))).toBe(true);
  });
});
