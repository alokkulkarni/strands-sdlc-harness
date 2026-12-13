// E1 inventory (REQ-RE-001): inventory.json for a fixture repository — languages and LOC, builds, modules, entry
// points, APIs, jobs, schemas, config, hotspots and ownership from git history, findings. history.json beside it.
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { runHistory, runInventory, type Inventory } from "../src/inventory.js";
import { FIXTURES, REPO_FIXTURES, put, scratch } from "./helpers.js";

describe("inventory", () => {
  it("sample-java-service", async () => {
    const dir = scratch(join(REPO_FIXTURES, "sample-java-service"), { git: true });
    const { inventory: inv } = await runInventory(dir);
    const file = JSON.parse(
      readFileSync(join(dir, ".harness/re/inventory.json"), "utf8"),
    ) as Inventory;
    expect(file).toEqual(inv);
    expect(existsSync(join(dir, ".harness/re/history.json"))).toBe(true);
    expect(inv.languages.map((l) => l.language)).toEqual(["Java", "SQL"]);
    expect(inv.builds).toEqual([{ system: "maven", manifest: "pom.xml" }]);
    expect(inv.modules).toMatchObject([
      {
        id: "module:.",
        dir: ".",
        system: "maven",
        name: "sample-java-service",
        source: { file: "pom.xml", startLine: 1 },
      },
    ]);
    const base = "src/main/java/com/example/accounts/AccountsApplication.java";
    expect(inv.entryPoints.map((e) => e.id)).toEqual([
      `symbol:${base}#AccountsApplication`,
      `symbol:${base}#AccountsApplication.main`,
    ]);
    expect(inv.apis).toEqual([
      {
        id: "endpoint:src/main/java/com/example/accounts/AccountController.java#GET /api/accounts/{id}",
        method: "GET",
        path: "/api/accounts/{id}",
        framework: "spring",
        handler:
          "symbol:src/main/java/com/example/accounts/AccountController.java#AccountController.get",
        source: {
          file: "src/main/java/com/example/accounts/AccountController.java",
          startLine: 18,
          endLine: 21,
        },
      },
    ]);
    expect(inv.schemas).toEqual([
      { kind: "sql", path: "src/main/resources/schema.sql" },
      { kind: "sql", path: "src/test/resources/test-data.sql" },
    ]);
    expect(inv.config).toEqual(
      expect.arrayContaining([
        ".env.example",
        "compose.yaml",
        "src/main/resources/application.yaml",
      ]),
    );
    expect(inv.hotspots.length).toBeGreaterThan(0);
    expect(inv.hotspots[0]).toMatchObject({ commits: 1 });
    expect(inv.ownership).toEqual([
      { module: "module:.", owners: [{ author: "Test", commits: 1, share: 1 }] },
    ]);
    expect(inv.findings).toEqual([]);
    expect(inv.totals.parsedFiles).toBe(8); // 6 Java + 2 SQL
    expect(Object.keys(inv.grammars)).toHaveLength(8);
  });

  it("sample-react-web", async () => {
    const dir = scratch(join(REPO_FIXTURES, "sample-react-web"), { git: true });
    const { inventory: inv } = await runInventory(dir);
    expect(inv.languages[0]?.language).toBe("TypeScript");
    expect(inv.builds).toEqual([{ system: "npm", manifest: "package.json" }]);
    expect(inv.modules).toMatchObject([
      { id: "module:.", system: "npm", name: "sample-react-web" },
    ]);
    expect(inv.apis).toEqual([]);
    expect(inv.hotspots.map((h) => h.path)).toContain("src/AccountPage.tsx");
    expect(inv.findings).toEqual([]);
  });

  it("npm main and bin, and @Scheduled jobs", async () => {
    const dir = scratch({ web: join(FIXTURES, "ts"), jobs: join(FIXTURES, "kotlin") });
    put(
      dir,
      "web/package.json",
      '{\n  "name": "orders-web",\n  "main": "dist/index.js",\n  "bin": { "orders": "bin/orders.js" }\n}\n',
    );
    put(dir, "web/bad/package.json", "{ not json\n");
    const { inventory: inv } = await runInventory(dir);
    expect(inv.entryPoints.filter((e) => e.id.startsWith("web/"))).toEqual([
      {
        id: "web/package.json#main",
        name: "dist/index.js",
        source: { file: "web/package.json", startLine: 3, endLine: 3 },
      },
      {
        id: "web/package.json#bin:orders",
        name: "bin/orders.js",
        source: { file: "web/package.json", startLine: 4, endLine: 4 },
      },
    ]);
    expect(inv.jobs).toEqual([
      {
        id: "job:jobs/src/main/kotlin/com/acme/orders/store/OrderStore.kt#OrderStore.purge",
        schedule: "0 0 * * * *",
        source: {
          file: "jobs/src/main/kotlin/com/acme/orders/store/OrderStore.kt",
          startLine: 9,
          endLine: 10,
        },
      },
    ]);
    expect(inv.hotspots).toEqual([]); // not a repository: no history
    const h = await runHistory(dir);
    expect(h.history.commits).toBe(0);
  });
});
