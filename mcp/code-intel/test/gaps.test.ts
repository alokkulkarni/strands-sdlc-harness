// The graph says where it is incomplete: every bound that drops something is counted in the run result,
// inventory.json and deps (REQ-RE-002, REQ-RE-007: an agent or the citations gate must know when the graph is partial).
import { describe, expect, it } from "vitest";
import { runDeps } from "../src/deps.js";
import { runInventory } from "../src/inventory.js";
import { extract } from "../src/pipeline.js";
import { jsonl, put, scratch } from "./helpers.js";

describe("resolution prefers the same file before the ambiguity cap", () => {
  it("a same-file Builder is found among 65 others; a far reference to Builder is counted as ambiguous", async () => {
    const dir = scratch({});
    for (let i = 0; i < 65; i++) put(dir, `lib/b${i}.ts`, "export class Builder {}\n");
    put(dir, "app/local.ts", "class Builder {}\nexport class Child extends Builder {}\n");
    put(dir, "app/far.ts", "export class Other extends Builder {}\n");
    const r = await extract(dir);
    const extendsRows = jsonl(dir).filter((x) => x.type === "edge" && x.kind === "EXTENDS");
    expect(extendsRows.map((e) => `${e.from} -> ${e.to} ${e.confidence}`)).toEqual([
      "symbol:app/local.ts#Child -> symbol:app/local.ts#Builder high",
    ]);
    expect(r.gaps.ambiguousNames).toBe(1);
  });
});

describe("gap counts", () => {
  it("calls with too many targets, subtrees past the depth limit, long receivers", async () => {
    const dir = scratch({});
    put(dir, "A.java", `class A {\n${"  void f(int a) {}\n".repeat(9)}  void g() { f(1); }\n}\n`);
    put(dir, "chain.ts", `x${".f()".repeat(1200)};\n`);
    put(dir, "B.java", `class B { void m() { x${".f()".repeat(60)}.g(); } }\n`);
    const r = await extract(dir);
    expect(r.gaps).toMatchObject({ ambiguousNames: 0, ambiguousCalls: 1 });
    expect(r.gaps.deepSubtrees).toBeGreaterThan(0);
    expect(r.gaps.longReceivers).toBeGreaterThan(0);
    const { inventory } = await runInventory(dir);
    expect(inventory.gaps).toEqual(r.gaps);
    // Counts survive an incremental run that parses nothing.
    expect((await extract(dir)).gaps).toEqual(r.gaps);
  });

  it("deps says when client-endpoint matching hit its budget", async () => {
    const dir = scratch({});
    put(dir, "s.ts", Array.from({ length: 1001 }, (_, i) => `app.get("/:x/a${i}", h);`).join("\n"));
    put(dir, "c.ts", Array.from({ length: 1000 }, (_, i) => `fetch("/{}/b${i}");`).join("\n"));
    const { deps } = await runDeps(dir);
    expect(deps.services.linksTruncated).toBe(true);
    expect(deps.gaps).toMatchObject({ ambiguousNames: 0, linksTruncated: true });
  });
});
