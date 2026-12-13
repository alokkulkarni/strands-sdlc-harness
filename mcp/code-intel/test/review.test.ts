// M11c review (critic and validator): sme-confirmed bound to the B4 review (REQ-RE-004, the M04 carry); coverage
// counts only covered rows and never negative lines (REQ-RE-009); the citation sample linear, bounded and fail-closed
// (REQ-RE-007, rules a/d/e/e2); product writes refuse links (REQ-SEC-006); capture keeps what it cannot redo
// (REQ-RE-005); screens and navigation bounded in the linker (rule e).
import {
  chmodSync,
  existsSync,
  mkdtempSync,
  readFileSync,
  symlinkSync,
  writeFileSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { checkCitations, collectCitations, MAX_PER_DOCUMENT } from "../src/citations.js";
import { runCoverage } from "../src/coverage.js";
import { runInventory } from "../src/inventory.js";
import { extract } from "../src/pipeline.js";
import { MAX_RULES, ruleCandidates, validateRegister, type Rule } from "../src/rules.js";
import { uiCapture, uiInventory } from "../src/ui.js";
import { FIXTURES, jsonl, put, scratch } from "./helpers.js";

const J = "svc/src/main/java/com/acme/pay/Payments.java";
const rule = (o: Record<string, unknown> = {}): Rule =>
  ({
    id: "BR-PAY-001",
    name: "Large payments need approval",
    domain: "payments",
    condition: "the amount is over 10000",
    action: "approval",
    sources: [`${J}:L7`],
    confidence: "high",
    status: "reviewed",
    inconsistency: { with: ["web"], difference: "web uses 5000" },
    ...o,
  }) as Rule;
const register = (rules: unknown[]) =>
  JSON.stringify({ schemaVersion: 1, repo: "pay", extractedAt: "2026-11-01T00:00:00Z", rules });
const AT = "2026-11-02T10:00:00Z";
const confirmed = (o: Record<string, unknown> = {}) =>
  rule({ status: "sme-confirmed", confirmedBy: "@sme", confirmedAt: AT, ...o });

describe("sme-confirmed is bound to the passing B4 review", () => {
  it("a real SME's name is not enough: without the review, or not matching it, or changed since, it fails", async () => {
    const d = scratch(join(FIXTURES, "rules"), { git: true });
    await extract(d);
    put(d, ".harness/re/rules/register.json", register([confirmed()]));
    const c = await ruleCandidates(d);
    const smes = ["@sme"];
    expect(
      validateRegister(d, c, {
        smes,
        noConfirmation: "no passing sme-rule-confirmation verdict on B4",
      }).problems,
    ).toEqual([
      "BR-PAY-001: sme-confirmed without a passing SME review on B4 (no passing sme-rule-confirmation verdict on B4)",
    ]);
    const reviewed = [rule()];
    expect(
      validateRegister(d, c, { smes, confirmation: { by: "@sme", at: AT, reviewed } }).problems,
    ).toEqual([]);
    expect(
      validateRegister(d, c, {
        smes,
        confirmation: { by: "@sme", at: "2026-11-03T00:00:00Z", reviewed },
      }).problems,
    ).toEqual([
      "BR-PAY-001: confirmedBy and confirmedAt are not the B4 review's (@sme, 2026-11-03T00:00:00Z)",
    ]);
    put(d, ".harness/re/rules/register.json", register([confirmed({ action: "something else" })]));
    expect(
      validateRegister(d, c, { smes, confirmation: { by: "@sme", at: AT, reviewed } }).problems,
    ).toEqual(["BR-PAY-001: changed since the SMEs' review, or not in the register they reviewed"]);
  });

  it("a rule the SMEs saw as extracted (not reviewed) cannot be sme-confirmed", async () => {
    const d = scratch(join(FIXTURES, "rules"), { git: true });
    await extract(d);
    put(d, ".harness/re/rules/register.json", register([confirmed()]));
    const v = validateRegister(d, await ruleCandidates(d), {
      smes: ["@sme"],
      confirmation: { by: "@sme", at: AT, reviewed: [rule({ status: "extracted" })] },
    });
    expect(v.problems).toEqual([
      "BR-PAY-001: was extracted, not reviewed, in the register the SMEs reviewed",
    ]);
  });

  it("inventory.json through a symlink is refused", async () => {
    const d = scratch(join(FIXTURES, "rules"), { git: true });
    await extract(d);
    const outside = mkdtempSync(join(tmpdir(), "outside-"));
    writeFileSync(join(outside, "victim"), "keep");
    symlinkSync(join(outside, "victim"), join(d, ".harness/re/inventory.json"));
    await expect(runInventory(d)).rejects.toThrow(
      "refused: .harness/re/inventory.json is a symlink",
    );
    expect(readFileSync(join(outside, "victim"), "utf8")).toBe("keep");
  });

  it("coverage counts only covered rows, and never negative lines", async () => {
    const d = scratch(join(FIXTURES, "rules"), { git: true });
    await extract(d);
    put(d, ".harness/re/rules/register.json", register([confirmed(), rule({ id: "BR-PAY-002" })]));
    put(d, "docs/knowledge/a.md", `---\nsources:\n  - ${J}:L500-L600\n---\nSee ${J}:L7.\n`);
    const none = await runCoverage(d);
    expect(none.rules).toMatchObject({ total: 2, smeConfirmed: 0, claimed: 1 });
    expect(none.lines).toMatchObject({ cited: 1 });
    expect(none.files).toMatchObject({ cited: 1 });
    const with_ = await runCoverage(d, "docs/knowledge", {
      confirmation: { by: "@sme", at: AT, reviewed: [rule()] },
    });
    expect(with_.rules).toMatchObject({ total: 2, smeConfirmed: 1, claimed: 1, percent: 50 });
    expect(with_.generated).toEqual({ files: 0, lines: 0, inTotals: 0, paths: [] });
    expect(with_.clamped).toEqual({ count: 1, citations: [`${J}:L500-L600`] });
  });

  it("a register over the cap is refused, not partly checked", async () => {
    const d = scratch(join(FIXTURES, "rules"), { git: true });
    await extract(d);
    put(
      d,
      ".harness/re/rules/register.json",
      register(
        Array.from({ length: MAX_RULES + 1 }, (_, i) =>
          rule({ id: `BR-PAY-${String(i).padStart(4, "0")}` }),
        ),
      ),
    );
    const v = validateRegister(d, [], {});
    expect(v.ok).toBe(false);
    expect(v.problems).toEqual([
      `the register has ${MAX_RULES + 1} rules: at most ${MAX_RULES} are checked`,
    ]);
  });

  it("candidates cap long literal values", async () => {
    const d = scratch(join(FIXTURES, "rules"), { git: true });
    put(d, "web/src/long.ts", `export const f = (s: string) => s === "${"x".repeat(5000)}";\n`);
    const c = await ruleCandidates(d);
    const long = c.candidates.find((x) => x.citation.startsWith("web/src/long.ts"));
    expect(long?.value.length).toBeLessThanOrEqual(201);
  });
});

describe("the citation sample is linear, bounded and fail-closed", () => {
  it("a markdown file of 200 KB of @ is scanned in linear time", () => {
    const d = scratch(join(FIXTURES, "rules"));
    put(d, "docs/knowledge/at.md", "@".repeat(200_000));
    const t = Date.now();
    collectCitations(d, ["docs/knowledge/"]);
    expect(Date.now() - t).toBeLessThan(1500);
  });

  it("a missing output refuses; no citations at all fails; a document over the cap fails", async () => {
    const d = scratch(join(FIXTURES, "rules"), { git: true });
    expect(() => collectCitations(d, ["docs/knowledge/"])).toThrow(
      "refused: output docs/knowledge does not exist",
    );
    put(d, "docs/knowledge/a.md", "# nothing cited\n");
    const empty = checkCitations(d, ["docs/knowledge/"], { percent: 20, seed: 1 });
    expect(empty.failed).toBe(1);
    expect(empty.problems).toEqual(["no citations in docs/knowledge/"]);
    expect(empty.uncited).toEqual(["docs/knowledge/a.md"]);
    put(d, "docs/knowledge/b.md", `${J}:L7 `.repeat(MAX_PER_DOCUMENT + 1));
    const big = checkCitations(d, ["docs/knowledge/"], { percent: 1, seed: 1 });
    expect(big.problems).toContain(
      `docs/knowledge/b.md has more than ${MAX_PER_DOCUMENT} citations: split it`,
    );
  });

  it("an output reached through a symlinked directory is refused", () => {
    const d = scratch(join(FIXTURES, "rules"));
    const outside = mkdtempSync(join(tmpdir(), "outside-"));
    put(outside, "knowledge/x.md", `${J}:L7\n`);
    symlinkSync(join(outside, "knowledge"), join(d, "docs-link"));
    expect(() => collectCitations(d, ["docs-link/"])).toThrow("refused: docs-link is a symlink");
  });
});

describe("product writes refuse links", () => {
  it("coverage.json and the UI folder through a symlink are refused; the target is untouched", async () => {
    const d = scratch(join(FIXTURES, "rules"), { git: true });
    await extract(d);
    const outside = mkdtempSync(join(tmpdir(), "outside-"));
    writeFileSync(join(outside, "victim"), "keep");
    symlinkSync(join(outside, "victim"), join(d, ".harness/re/coverage.json"));
    await expect(runCoverage(d)).rejects.toThrow("refused: .harness/re/coverage.json is a symlink");
    expect(readFileSync(join(outside, "victim"), "utf8")).toBe("keep");
    symlinkSync(outside, join(d, ".harness/re/ui"));
    await expect(uiInventory(d)).rejects.toThrow("refused: .harness/re/ui is a symlink");
    expect(existsSync(join(outside, "screens.json"))).toBe(false);
  });
});

describe("capture keeps what it cannot redo", () => {
  it("a manual capture of a screen web capture cannot reach is kept", async () => {
    const d = scratch(join(FIXTURES, "ui"), { git: true });
    await uiInventory(d);
    const png = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 1]);
    put(d, ".harness/re/ui/screenshots/accounts-id.png", "");
    writeFileSync(join(d, ".harness/re/ui/screenshots/accounts-id.png"), png);
    const dir = mkdtempSync(join(tmpdir(), "pw-"));
    const bin = join(dir, "playwright");
    writeFileSync(
      bin,
      `#!/usr/bin/env node\nrequire("node:fs").writeFileSync(process.argv[process.argv.length - 1], Buffer.from(${JSON.stringify([...png])}));\n`,
    );
    chmodSync(bin, 0o755);
    const r = await uiCapture(d, { base: "http://127.0.0.1:4173", playwright: bin });
    expect(r.captured).toEqual(["index"]);
    const inv = JSON.parse(readFileSync(join(d, ".harness/re/ui/screens.json"), "utf8"));
    expect(inv.screens.map((s: { screenshot?: string }) => s.screenshot)).toEqual([
      "screenshots/index.png",
      "screenshots/accounts-id.png",
    ]);
  });
});

describe("screens and navigation in the linker are bounded", () => {
  it("3,000 routes and 3,000 links extract quickly; screens are capped", async () => {
    const d = scratch(join(FIXTURES, "ui"), { git: true });
    const routes = Array.from(
      { length: 3000 },
      (_, i) => `<Route path="/r${i}/:id" element={<Home />} />`,
    );
    const links = Array.from({ length: 3000 }, (_, i) => `<Link to="/r${i}/1">x</Link>`);
    put(
      d,
      "src/Many.tsx",
      `export function Many() { return (<>${routes.join("")}${links.join("")}</>); }\n`,
    );
    const t = Date.now();
    await extract(d);
    expect(Date.now() - t).toBeLessThan(15_000);
    const screens = jsonl(d).filter((r) => r.kind === "Screen");
    expect(screens.length).toBe(2000);
  });
});
