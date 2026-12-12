// M12d (REQ-MIG-007, SDD 06 §7, DEV-057): the decomposition proposal harness re deps writes next to the four levels —
// candidates (one per code module, a dependency cycle as one), their data access (tables written, read, owned) and
// coupling, the shared tables a decomposition must resolve, cross-context reads, unowned tables, and what is excluded
// and why. One deterministic rule, checked on a hand-computed graph and on fixtures/sample-monolith-dotnet.
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { decomposition, runDeps, type Deps } from "../src/deps.js";
import { REPO_FIXTURES, scratch } from "./helpers.js";

const span = { file: "x.cs", startLine: 1, endLine: 1 };
const use = (module: string) => ({ module, symbol: `${module}#f`, source: span });
const table = (name: string, writers: string[], readers: string[]) => ({
  table: name,
  defined: null,
  readers: readers.map(use),
  writers: writers.map(use),
  modules: [...new Set([...readers, ...writers])].sort(),
  shared: new Set([...readers, ...writers]).size > 1,
});
const edge = (from: string, to: string, imports = 0, calls = 0, inherits = 0) => ({
  from,
  to,
  imports,
  calls,
  inherits,
  citations: [],
});
const metric = (module: string) => ({ module, afferent: 0, efferent: 0, instability: null });
const gaps = {
  ambiguousNames: 0,
  ambiguousCalls: 2,
  deepSubtrees: 0,
  longReceivers: 0,
  unresolvedChannels: 0,
  unresolvedEntities: 0,
  testTargetsDropped: 0,
  ruleTagsDropped: 0,
  linksTruncated: false,
};

describe("the decomposition proposal (DEV-057)", () => {
  it("one candidate per code module, a cycle as one; data access, coupling, shared tables, cross reads, exclusions", () => {
    const [a, b, c, d] = ["module:a", "module:b", "module:c", "module:d"];
    const deps = {
      gaps,
      modules: {
        edges: [
          edge(a, b, 0, 2),
          edge(a, c, 0, 0, 1),
          edge(c, d, 1),
          edge(d, c, 0, 1),
          edge("module:tests/T", a, 0, 3),
        ],
        metrics: [".", "a", "b", "c", "d", "lonely", "tests/T"].map((m) => metric(`module:${m}`)),
        cycles: [[c, d]],
      },
      data: {
        tables: [
          table("t1", [a, b], [c]),
          table("t2", [a], [b, c]),
          table("t3", [c], [d]),
          table("t4", [], [b]),
          table("t5", ["module:tests/T"], []),
          // a production module and a test module write one table: shared, the excluded writer named (critic major)
          table("t6", [b, "module:tests/T"], []),
        ],
      },
    } as unknown as Deps;
    const p = decomposition(deps);
    expect(p.rule).toMatch(/one candidate per code module/);
    expect(p.gaps).toEqual(gaps);
    expect(p.candidates).toEqual([
      {
        id: a,
        modules: [a],
        writes: ["t1", "t2"],
        reads: [],
        owns: ["t2"],
        afferent: 0,
        efferent: 2,
        instability: 1,
        dependsOn: [
          { candidate: b, imports: 0, calls: 2, inherits: 0 },
          { candidate: c, imports: 0, calls: 0, inherits: 1 },
        ],
      },
      {
        id: b,
        modules: [b],
        writes: ["t1", "t6"],
        reads: ["t2", "t4"],
        owns: [],
        afferent: 1,
        efferent: 0,
        instability: 0,
        dependsOn: [],
      },
      {
        id: c,
        modules: [c, d],
        writes: ["t3"],
        reads: ["t1", "t2", "t3"],
        owns: ["t3"],
        afferent: 1,
        efferent: 0,
        instability: 0,
        dependsOn: [],
      },
    ]);
    expect(p.sharedTables).toEqual([
      { table: "t1", writers: [a, b], readers: [c], excludedWriters: [] },
      { table: "t6", writers: [b], readers: [], excludedWriters: ["module:tests/T"] },
    ]);
    expect(p.crossReads).toEqual([{ table: "t2", owner: a, readers: [b, c] }]);
    // read and written by no candidate: listed, with an excluded module's writes named (rule e: nothing vanishes)
    expect(p.unowned).toEqual([
      { table: "t4", readers: [b], excludedWriters: [] },
      { table: "t5", readers: [], excludedWriters: ["module:tests/T"] },
    ]);
    expect(p.excluded).toEqual([
      { module: "module:.", reason: "no module edge and no table use", writes: [], reads: [] },
      { module: "module:lonely", reason: "no module edge and no table use", writes: [], reads: [] },
      { module: "module:tests/T", reason: "a test module", writes: ["t5", "t6"], reads: [] },
    ]);
    expect(p.rule).toMatch(/excluded modules' table use is reported, not proposed/);
  });

  it("recognises test modules by a test/tests segment or a .Tests/.Test name, any case", () => {
    const deps = {
      gaps,
      modules: {
        edges: [
          edge("module:src/App.Tests", "module:src/App"),
          edge("module:Test/x", "module:src/App"),
          edge("module:src/App.Test", "module:src/App"),
          edge("module:src/Contest", "module:src/App"),
        ],
        metrics: [],
        cycles: [],
      },
      data: { tables: [] },
    } as unknown as Deps;
    const p = decomposition(deps);
    expect(p.candidates.map((x) => x.id)).toEqual(["module:src/App", "module:src/Contest"]);
    expect(p.excluded.map((x) => x.module)).toEqual([
      "module:Test/x",
      "module:src/App.Test",
      "module:src/App.Tests",
    ]);
  });

  it("stays linear in modules and tables (rule a)", () => {
    const n = 4000;
    const mods = Array.from({ length: n }, (_, i) => `module:m${i}`);
    const deps = {
      gaps,
      modules: {
        edges: mods.slice(1).map((m, i) => edge(m, mods[i] as string, 0, 1)),
        metrics: mods.map(metric),
        cycles: [],
      },
      data: { tables: mods.map((m, i) => table(`t${i}`, [m], [mods[(i + 1) % n] as string])) },
    } as unknown as Deps;
    const t = performance.now();
    const p = decomposition(deps);
    expect(performance.now() - t).toBeLessThan(2_000);
    expect(p.candidates).toHaveLength(n);
    expect(p.crossReads).toHaveLength(n);
  });

  it("puts one dependency cycle of 20k modules together in linear time (critic minor)", () => {
    const n = 20_000;
    const mods = Array.from({ length: n }, (_, i) => `module:m${i}`);
    const deps = {
      gaps,
      modules: {
        edges: mods.map((m, i) => edge(m, mods[(i + 1) % n] as string, 0, 1)),
        metrics: mods.map(metric),
        cycles: [mods],
      },
      data: { tables: [] },
    } as unknown as Deps;
    let best = Number.POSITIVE_INFINITY;
    let p = decomposition(deps);
    for (let i = 0; i < 5; i++) {
      const t = performance.now();
      p = decomposition(deps);
      best = Math.min(best, performance.now() - t);
    }
    expect(best).toBeLessThan(500);
    expect(p.candidates).toHaveLength(1);
    expect(p.candidates[0]?.modules).toHaveLength(n);
  });

  it("on the .NET monolith fixture: five candidates, customers shared by Orders and Billing", async () => {
    const dir = scratch(join(REPO_FIXTURES, "sample-monolith-dotnet"), { git: true });
    const { written } = await runDeps(dir);
    expect(written).toContain(".harness/re/deps/decomposition.json");
    const p = JSON.parse(readFileSync(join(dir, ".harness/re/deps/decomposition.json"), "utf8"));
    const ids = ["Billing", "Data", "Inventory", "Orders", "Web"].map((m) => `module:src/${m}`);
    expect(p.candidates.map((x: { id: string }) => x.id)).toEqual(ids);
    const orders = p.candidates.find((x: { id: string }) => x.id === "module:src/Orders");
    expect(orders).toMatchObject({
      writes: ["customers", "order_lines", "orders"],
      owns: ["order_lines", "orders"],
      afferent: 2,
      efferent: 1,
    });
    expect(p.sharedTables).toEqual([
      {
        table: "customers",
        writers: ["module:src/Billing", "module:src/Orders"],
        readers: [],
        excludedWriters: [],
      },
    ]);
    expect(p.crossReads).toEqual([
      { table: "order_lines", owner: "module:src/Orders", readers: ["module:src/Inventory"] },
      { table: "orders", owner: "module:src/Orders", readers: ["module:src/Billing"] },
    ]);
    expect(p.unowned).toEqual([
      { table: "products", readers: ["module:src/Inventory"], excludedWriters: [] },
    ]);
    expect(p.excluded).toEqual([
      { module: "module:.", reason: "no module edge and no table use", writes: [], reads: [] },
      { module: "module:tests/Monolith.Tests", reason: "a test module", writes: [], reads: [] },
    ]);
  });
});
