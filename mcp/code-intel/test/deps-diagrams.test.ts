// REQ-RE-003 (SDD 05 §2 E6, §3): each dependency level exported as JSON and as a draw.io diagram; libraries carry
// licences and CVEs from syft's CycloneDX SBOM and grype's report when dependency-analyst has run them. The SBOM and
// the report are files in the repository (untrusted, bounded: rule e2).
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { runDeps } from "../src/deps.js";
import { REPO_FIXTURES, put, scratch, stampScan } from "./helpers.js";

const read = (root: string, rel: string): string => readFileSync(join(root, rel), "utf8");
const WEB = "org.springframework.boot:spring-boot-starter-web";

describe("dependency diagrams", () => {
  it("one .drawio per level next to the JSON", async () => {
    const d = scratch(join(REPO_FIXTURES, "sample-java-service"), { git: true });
    const r = await runDeps(d);
    expect(r.written).toEqual(
      expect.arrayContaining([
        ".harness/re/deps/diagrams/libraries.drawio",
        ".harness/re/deps/diagrams/modules.drawio",
        ".harness/re/deps/diagrams/services.drawio",
        ".harness/re/deps/diagrams/data.drawio",
      ]),
    );
    for (const level of ["libraries", "modules", "services", "data"])
      expect(read(d, `.harness/re/deps/diagrams/${level}.drawio`)).toMatch(
        /^<mxfile[^>]*>\s*<diagram name="[a-z]+ dependencies"/,
      );
    expect(read(d, ".harness/re/deps/diagrams/libraries.drawio")).toContain(`value="${WEB}"`);
    expect(read(d, ".harness/re/deps/diagrams/services.drawio")).toContain(
      'value="GET /api/accounts/{id}"',
    );
    expect(read(d, ".harness/re/deps/diagrams/data.drawio")).toContain('value="account"');
  });

  it("labels are escaped (a module directory or table name is repository text)", async () => {
    const d = scratch(join(REPO_FIXTURES, "sample-java-service"), { git: true });
    put(d, 'x<y>&"z/package.json', JSON.stringify({ name: "x", dependencies: { "a&b": "1.0.0" } }));
    await runDeps(d);
    const modules = read(d, ".harness/re/deps/diagrams/modules.drawio");
    expect(modules).toContain('value="x&lt;y&gt;&amp;&quot;z"');
    expect(modules).not.toContain("x<y>");
    expect(read(d, ".harness/re/deps/diagrams/libraries.drawio")).toContain(
      'value="a&amp;b@1.0.0"',
    );
  });
});

describe("licences and CVEs", () => {
  const sbom = {
    bomFormat: "CycloneDX",
    specVersion: "1.6",
    components: [
      {
        name: "spring-boot-starter-web",
        group: "org.springframework.boot",
        version: "3.5.0",
        licenses: [{ license: { id: "Apache-2.0" } }],
      },
      {
        name: "h2",
        group: "com.h2database",
        version: "2.3.232",
        licenses: [{ license: { name: "EPL 1.0" } }, { expression: "MPL-2.0 OR EPL-1.0" }],
      },
    ],
  };
  const vulns = {
    matches: [
      {
        vulnerability: { id: "CVE-2026-0001", severity: "High" },
        artifact: {
          name: "spring-boot-starter-web",
          version: "3.5.0",
          purl: "pkg:maven/org.springframework.boot/spring-boot-starter-web@3.5.0",
        },
      },
    ],
  };

  it("merged from .harness/re/deps/sbom.cdx.json and vulns.json when present", async () => {
    const d = scratch(join(REPO_FIXTURES, "sample-java-service"), { git: true });
    put(d, ".harness/re/deps/sbom.cdx.json", JSON.stringify(sbom));
    put(d, ".harness/re/deps/vulns.json", JSON.stringify(vulns));
    stampScan(d); // as harness re deps stamps its own scan (M4)
    const { deps } = await runDeps(d);
    expect(deps.libraries).toMatchObject({
      licencesFrom: ".harness/re/deps/sbom.cdx.json (syft test)",
      vulnerabilitiesFrom: ".harness/re/deps/vulns.json (grype test, DB test)",
    });
    const web = deps.libraries.libraries.find((l) => l.name === WEB);
    expect(web).toMatchObject({
      licences: ["Apache-2.0"],
      resolvedVersion: "3.5.0",
      vulnerabilities: [{ id: "CVE-2026-0001", severity: "High" }],
    });
    const h2 = deps.libraries.libraries.find((l) => l.name === "com.h2database:h2");
    expect(h2).toMatchObject({ licences: ["EPL 1.0", "MPL-2.0 OR EPL-1.0"], vulnerabilities: [] });
  });

  it("without them, says what produces them; a file it cannot trust is skipped with the reason", async () => {
    const d = scratch(join(REPO_FIXTURES, "sample-java-service"), { git: true });
    const { deps } = await runDeps(d);
    expect(deps.libraries).toMatchObject({ licencesFrom: null, vulnerabilitiesFrom: null });
    expect(deps.libraries.libraries[0]).not.toHaveProperty("licences");
    put(d, ".harness/re/deps/sbom.cdx.json", "{ nope");
    stampScan(d);
    const again = await runDeps(d);
    expect(again.deps.libraries).toMatchObject({
      licencesFrom: null,
      skipped: [
        {
          path: ".harness/re/deps/sbom.cdx.json",
          reason: ".harness/re/deps/sbom.cdx.json is not valid JSON",
        },
      ],
    });
  });
});

describe("licences and CVEs: matching", () => {
  it("scoped npm packages by group/name and purl; a pinned version must agree", async () => {
    const d = scratch(join(REPO_FIXTURES, "sample-java-service"), { git: true });
    put(
      d,
      "web/package.json",
      JSON.stringify({ name: "web", dependencies: { "@acme/ui": "^1.2.0", lodash: "4.17.21" } }),
    );
    put(
      d,
      ".harness/re/deps/sbom.cdx.json",
      JSON.stringify({
        components: [
          { group: "@acme", name: "ui", version: "1.2.0", licenses: [{ license: { id: "MIT" } }] },
          { name: "lodash", version: "9.9.9", licenses: [{ license: { id: "MIT" } }] },
          { version: "1" },
        ],
      }),
    );
    put(
      d,
      ".harness/re/deps/vulns.json",
      JSON.stringify({
        matches: [
          {
            vulnerability: { id: "GHSA-1" },
            artifact: { name: "ui", version: "1.2.0", purl: "pkg:npm/%40acme/ui@1.2.0" },
          },
          { vulnerability: { id: "CVE-OLD" }, artifact: { name: "ui", version: "0.1.0" } },
          { vulnerability: {}, artifact: { name: "x" } },
        ],
      }),
    );
    stampScan(d);
    const { deps } = await runDeps(d);
    const ui = deps.libraries.libraries.find((l) => l.name === "@acme/ui");
    expect(ui).toMatchObject({
      licences: ["MIT"],
      resolvedVersion: "1.2.0",
      vulnerabilities: [{ id: "GHSA-1", severity: "Unknown" }],
    });
    const lodash = deps.libraries.libraries.find((l) => l.name === "lodash");
    expect(lodash).not.toHaveProperty("licences");
    expect(lodash?.vulnerabilities).toEqual([]);
  });
});
