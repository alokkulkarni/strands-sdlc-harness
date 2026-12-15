// Untrusted repositories must not hang reverse engineering (REQ-RE-010, REQ-SEC-006, NFR-003): every scan of repo
// content is linear. Each case is a hostile input that used to take seconds to minutes. Scanner cases must finish in
// a second; cases that parse a ~1 MB file or run the whole pipeline get a few seconds (parsing dominates; coverage
// instrumentation slows them). A 20 s timeout makes a regression fail instead of hang. In CI every limit and timeout
// is tripled (SLOWER, D-47).
import { describe, expect, it } from "vitest";
import { extractFile } from "../src/extract/index.js";
import { scanDdl, scanSql } from "../src/extract/sql.js";
import { runDeps } from "../src/deps.js";
import { runInventory } from "../src/inventory.js";
import { libraries } from "../src/manifests.js";
import { extract } from "../src/pipeline.js";
import { link, type LinkInput } from "../src/link.js";
import { manifestName } from "../src/repo.js";
import { put, scratch } from "./helpers.js";

/** GitHub's ubuntu-24.04 runner times these cases 2-3x slower than an M-series Mac, so in CI each limit and timeout
 * is tripled (owner, D-47). A quadratic scan, tens of seconds to minutes, still fails. Locally they are as carried. */
const SLOWER = process.env.CI ? 3 : 1;
const LIMIT_MS = 1000;
const T = 20_000 * SLOWER;
/** Cases that time one ~1 MB parse several times (a retry, or growth's fastest-of-five) need more headroom. */
const T_HEAVY = 60_000 * SLOWER;

/** One timed run of f. */
async function timed<R>(f: () => R | Promise<R>): Promise<{ ms: number; r: R }> {
  const t0 = performance.now();
  const r = await f();
  return { ms: performance.now() - t0, r };
}

/** Runs f and checks it finished in about a second (the result is returned for sanity checks). Other processes'
 * load only ever adds time, so a run of a pure f over the limit is repeated (up to three runs) and the fastest is
 * judged: a loaded machine doesn't fail a linear scan, and a quadratic one stays over the limit on every run.
 * Stateful steps pass `retry: false`: `extract` is incremental (a repeat skips unchanged files), so a fast repeat
 * could hide a slow first run. */
async function fast<R>(
  f: () => R | Promise<R>,
  limit = LIMIT_MS,
  { retry = true }: { retry?: boolean } = {},
): Promise<R> {
  const max = limit * SLOWER;
  const first = await timed(f);
  let ms = first.ms;
  const r = first.r;
  for (let i = 1; retry && i < 3 && ms >= max; i++) ms = Math.min(ms, (await timed(f)).ms);
  expect(ms, `took ${Math.round(ms)} ms`).toBeLessThan(max);
  return r;
}

/** Time at n and 2n (after a warm-up), the fastest of five runs each: a linear scan grows ~2x, a quadratic one ~4x,
 * under any load. */
async function growth<R>(f: (n: number) => R | Promise<R>, n: number): Promise<number> {
  await f(n / 10);
  const best = async (m: number): Promise<number> => {
    let min = Infinity;
    for (let i = 0; i < 5; i++) min = Math.min(min, (await timed(() => f(m))).ms);
    return min;
  };
  const a = await best(n);
  const b = await best(2 * n);
  return b / Math.max(a, 1);
}

describe("manifests", () => {
  it("a Maven field followed by 60 KB of spaces", { timeout: T }, async () => {
    const pom = `<dependency><groupId>${" ".repeat(60_000)}</dependency>`;
    expect(await fast(() => libraries("pom.xml", pom, "m"))).toEqual([]);
  });

  it("70k unclosed <dependency> tags", { timeout: T }, async () => {
    expect(await fast(() => libraries("pom.xml", "<dependency>".repeat(70_000), "m"))).toEqual([]);
  });

  it("Maven fields keep their values, trimmed", async () => {
    const pom =
      "<dependency>\n <groupId> g </groupId><artifactId>a</artifactId><version>\n1\n</version></dependency>";
    expect(libraries("pom.xml", pom, "m").map((l) => `${l.name}@${l.version}`)).toEqual(["g:a@1"]);
  });

  it("a Gradle configuration followed by 200 KB of spaces", { timeout: T }, async () => {
    await fast(() => libraries("build.gradle", `implementation${" ".repeat(200_000)}`, "m"));
  });

  it("a SwiftPM package followed by 200 KB of spaces", { timeout: T }, async () => {
    await fast(() => libraries("Package.swift", `.package(url: "x",${" ".repeat(200_000)}`, "m"));
  });

  it("a go.mod of 1 MB of newlines", { timeout: T }, async () => {
    await fast(() => libraries("go.mod", "\n".repeat(1_000_000), "m"));
  });

  it("a package.json with 30k dependencies", { timeout: T }, async () => {
    const deps = Object.fromEntries(Array.from({ length: 30_000 }, (_, i) => [`p${i}`, "1.0.0"]));
    const json = JSON.stringify({ dependencies: deps }, null, 2);
    const libs = await fast(() => libraries("package.json", json, "m"));
    expect(libs).toHaveLength(30_000);
    expect(libs[29_999]?.source.startLine).toBe(30_002);
  });

  it("a pom with 70k unclosed <parent> tags", { timeout: T }, async () => {
    expect(
      await fast(() =>
        manifestName("pom.xml", `${"<parent>".repeat(70_000)}<artifactId>x</artifactId>`),
      ),
    ).toBe("x");
  });
});

describe("SQL", () => {
  it("50k unclosed CREATE TABLE … (", { timeout: T }, async () => {
    expect(await fast(() => scanDdl("create table x (".repeat(50_000)))).toEqual([]);
  });

  it("50k CREATE TABLE without a column list", { timeout: T }, async () => {
    expect(await fast(() => scanDdl(`${"create table x ".repeat(50_000)}(a int)`))).toHaveLength(1);
  });

  it("100k unclosed block comments and quotes", { timeout: T }, async () => {
    await fast(() => scanSql(`select 1 from t ${"/*".repeat(100_000)}`));
    await fast(() => scanDdl(`create table t (a int) ${"/*".repeat(100_000)}`));
    await fast(() => scanSql(`select 1 from t ${"'x".repeat(100_000)}`));
  });

  it("100k USING keywords", { timeout: T }, async () => {
    await fast(() => scanSql(`select 1 from t ${"using ".repeat(100_000)}`));
  });

  it("FROM with a 100k-table comma list", { timeout: T }, async () => {
    const uses = await fast(() => scanSql(`select * from a${", a".repeat(100_000)}`));
    expect(uses).toHaveLength(100_001);
  });

  it(
    "a 1 MB .sql file of comment lines, and of unclosed block comments",
    { timeout: T_HEAVY },
    async () => {
      const f = await fast(() => extractFile("x.sql", "--\n".repeat(330_000)), 2500);
      expect(await growth((n) => extractFile("x.sql", "--\n".repeat(n)), 100_000)).toBeLessThan(3);
      expect(f.lines).toBe(330_000);
      await fast(() => extractFile("y.sql", "/*".repeat(100_000)));
    },
  );
});

describe("parsed code", () => {
  it(
    "a long method chain: 50k calls (TypeScript, Java), 20k (Dart)",
    { timeout: T_HEAVY },
    async () => {
      await fast(() => extractFile("a.ts", `x${".f()".repeat(50_000)};\n`), 2500);
      await fast(
        () => extractFile("A.java", `class A { void m() { x${".f()".repeat(50_000)}; } }\n`),
        2500,
      );
      // Dart visits every call of the chain (siblings, not nesting). Linear: doubling the chain at most ~doubles the
      // time, whatever the machine's load (quadratic, before the fix, 50k calls took over 40 s).
      await fast(() => extractFile("a.dart", `void m() { x${".f()".repeat(50_000)}; }\n`), 10_000);
      expect(
        await growth((n) => extractFile("a.dart", `void m() { x${".f()".repeat(n)}; }\n`), 10_000),
      ).toBeLessThan(3);
    },
  );

  it("30k methods with the same name", { timeout: T }, async () => {
    const f = await fast(
      () => extractFile("A.java", `class A {\n${"  void f() {}\n".repeat(30_000)}}\n`),
      3000,
    );
    expect(f.nodes.filter((n) => n.kind === "Symbol")).toHaveLength(30_001);
  });

  it("a call whose first argument is a 100k-element array", { timeout: T }, async () => {
    await fast(() => extractFile("a.ts", `f([${"1,".repeat(100_000)}]);\n`), 2500);
  });
});

describe("linking and the outputs built on the graph", () => {
  it(
    "20k same-name functions called 20k times, 20k same-name classes extended",
    { timeout: T_HEAVY },
    async () => {
      const dir = scratch({});
      put(dir, "a.ts", "export function f() {}\n".repeat(20_000));
      put(dir, "b.ts", `import { f } from "./a";\n${"f();\n".repeat(20_000)}`);
      put(
        dir,
        "c.ts",
        `${"class A {}\n".repeat(20_000)}${"class B extends A {}\n".repeat(20_000)}`,
      );
      // sdlc-harness's 5 s, so 15 s in CI (D-47): one timed run under coverage takes 3.2 s on an M-series Mac and
      // 5.7-9.3 s on GitHub's ubuntu-24.04 runner; a quadratic link would still take minutes.
      const r = await fast(() => extract(dir), 5000, { retry: false });
      expect(r.counts.edges).toBeLessThan(200_000);
    },
  );

  it("20k clients, 20k endpoints and 5k tables read 20k times", { timeout: T_HEAVY }, async () => {
    const dir = scratch({});
    const n = 20_000;
    put(dir, "c.ts", Array.from({ length: n }, (_, i) => `fetch("/c/${i}/{}");`).join("\n"));
    put(dir, "s.ts", Array.from({ length: n }, (_, i) => `app.get("/s/${i}/:id", h);`).join("\n"));
    put(
      dir,
      "q.ts",
      Array.from({ length: n }, (_, i) => `q("SELECT a FROM t${i % 5000}");`).join("\n"),
    );
    await extract(dir);
    const { deps } = await fast(() => runDeps(dir), 4000, { retry: false });
    expect(deps.data.tables).toHaveLength(5000);
    expect(deps.services.links).toEqual([]);
  });

  it("2,000 modules", { timeout: T_HEAVY }, async () => {
    const dir = scratch({});
    for (let i = 0; i < 2000; i++) put(dir, `m${i}/package.json`, `{ "name": "m${i}" }\n`);
    await extract(dir);
    const { inventory } = await fast(() => runInventory(dir), 3000, { retry: false });
    expect(inventory.modules).toHaveLength(2001);
  });
});

describe("the graph's vocabulary (RE-3): topics, ORM, tests, rules, tokens", () => {
  it(
    "Gherkin: scenarios of one title, tag lines, one line of 100k tags",
    { timeout: T_HEAVY },
    async () => {
      const feature = (n: number): string =>
        `@rule:BR-1\nFeature: f\n${"@rule:BR-2 @smoke\nScenario: same\n  Given x\n".repeat(n)}`;
      const f = await fast(() => extractFile("a.feature", feature(20_000)), 2500);
      expect(f.nodes.filter((n) => n.kind === "Test")).toHaveLength(20_000);
      expect(await growth((n) => extractFile("a.feature", feature(n)), 10_000)).toBeLessThan(3);
      await fast(() => extractFile("b.feature", `${"@rule:R ".repeat(100_000)}\nScenario: s\n`));
      // F distinct feature tags × S scenarios: inherited tags are capped per block, so the output stays linear.
      const fs = (n: number): string =>
        `${Array.from({ length: n }, (_, i) => `@rule:F-${i}`).join(" ")}\nFeature: f\n${"Scenario: s\n".repeat(n)}`;
      const many = await fast(() => extractFile("d.feature", fs(20_000)), 2500);
      expect(many.refs.filter((r) => r.kind === "ruleTag")).toHaveLength(16 * 20_000);
      expect(await growth((n) => extractFile("d.feature", fs(n)), 10_000)).toBeLessThan(3);
      await fast(() => extractFile("c.feature", `Scenario:${" ".repeat(200_000)}\rx\n`));
    },
  );

  it("a stylesheet of 1 MB of token definitions and var() uses", { timeout: T_HEAVY }, async () => {
    const css = (n: number): string => "--a:1;b:var(--a)\n".repeat(n);
    await fast(() => extractFile("a.css", css(60_000)), 2500);
    expect(await growth((n) => extractFile("a.css", css(n)), 50_000)).toBeLessThan(3);
    await fast(() => extractFile("b.css", `x { color: ${"var(".repeat(100_000)} }`));
  });

  it(
    "Java: listeners with unresolved names, template sends, entities with many columns",
    { timeout: T_HEAVY },
    async () => {
      const java = (n: number): string =>
        `class A {\n  static final String T = "t";\n  private KafkaTemplate<String, String> k;\n${'  @KafkaListener(topics = {T, "${x}", Other.T}) void f() { k.send(T, "v"); }\n'.repeat(n)}}\n@Entity class E {\n${'  @Column(name = "c") private String c;\n'.repeat(n)}}\n`;
      const f = await fast(() => extractFile("A.java", java(5_000)), 3000);
      expect(f.refs.filter((r) => r.kind === "message")).toHaveLength(20_000);
      expect(await growth((n) => extractFile("A.java", java(n)), 2_000)).toBeLessThan(3);
    },
  );

  it(
    "one annotation or attribute with n positional arguments (Java, Kotlin, C#)",
    { timeout: T_HEAVY },
    async () => {
      const args = (n: number): string => Array.from({ length: n }, () => '"a"').join(",");
      const cases: [string, (n: number) => string][] = [
        ["A.java", (n) => `class A { @A({${args(n)}}) void f() {} @B(${args(n)}) void g() {} }\n`],
        ["A.kt", (n) => `class A { @A(${args(n)}) fun f() {} }\n`],
        ["A.cs", (n) => `class A { [A(${args(n)})] void F() {} }\n`],
      ];
      for (const [file, src] of cases) {
        await fast(() => extractFile(file, src(20_000)), 3000);
        expect(await growth((n) => extractFile(file, src(n)), 5_000), file).toBeLessThan(3);
      }
    },
  );

  it(
    "linking: one topic used n times, n entities with repositories, a test file of n cases importing n files, n token uses",
    { timeout: T_HEAVY },
    async () => {
      const input = (n: number): LinkInput => {
        const files = [
          { path: "t/a.test.ts", module: "module:.", lines: n },
          ...Array.from({ length: n }, (_, i) => ({
            path: `src/f${i}.ts`,
            module: "module:.",
            lines: 1,
          })),
        ];
        const symbols = Array.from({ length: n }, (_, i) => ({
          id: `symbol:src/f${i}.ts#E${i}`,
          name: `E${i}`,
          subkind: "class",
          parent: `file:src/f${i}.ts`,
          file: `src/f${i}.ts`,
          qualifiedName: `E${i}`,
        }));
        const refs: LinkInput["refs"] = [];
        for (let i = 0; i < n; i++) {
          const file = `src/f${i}.ts`;
          refs.push({
            file: "t/a.test.ts",
            ref: {
              kind: "import",
              from: "file:t/a.test.ts",
              target: `../src/f${i}`,
              relative: true,
              line: i + 1,
            },
          });
          refs.push({
            file: "t/a.test.ts",
            ref: { kind: "test", from: `test:t/a.test.ts#c${i}`, line: i + 1 },
          });
          refs.push({
            file,
            ref: {
              kind: "message",
              from: `file:${file}`,
              op: "PUBLISHES",
              channel: "Topic",
              name: "same",
              broker: "kafka",
              line: 1,
              confidence: "high",
            },
          });
          refs.push({
            file,
            ref: {
              kind: "entity",
              from: `symbol:${file}#E${i}`,
              name: `E${i}`,
              orm: "jpa",
              columns: [{ name: "c", line: 1, explicit: false }],
              joinTables: [],
              line: 1,
              endLine: 1,
            },
          });
          refs.push({
            file,
            ref: { kind: "ormSet", from: `file:${file}`, entity: `E${i}`, orm: "jpa", line: 1 },
          });
          refs.push({
            file,
            ref: { kind: "tokenDef", from: `file:${file}`, name: "--a", value: "1", line: 1 },
          });
          refs.push({
            file,
            ref: {
              kind: "tokenUse",
              from: `file:${file}`,
              name: "--a",
              line: 1,
              confidence: "high",
            },
          });
          refs.push({
            file,
            ref: { kind: "ruleTag", from: `file:${file}`, rule: "BR-1", line: 1 },
          });
        }
        return {
          files,
          modules: [{ id: "module:.", dir: "." }],
          symbols,
          refs,
          manifestLines: new Map(),
        };
      };
      const r = await fast(() => link(input(20_000)), 5000);
      expect(r.gaps.testTargetsDropped).toBe(20_000 - 8);
      expect(r.edges.filter((e) => e.kind === "TESTED_BY")).toHaveLength(8 * 20_000);
      expect(r.nodes.filter((x) => x.kind === "Table")).toHaveLength(20_000);
      const inputs = new Map<number, LinkInput>();
      for (const n of [500, 5_000, 10_000]) inputs.set(n, input(n));
      expect(await growth((n) => link(inputs.get(n) as LinkInput), 5_000)).toBeLessThan(3);
    },
  );
});
