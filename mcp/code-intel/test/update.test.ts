// M11 test 3 (REQ-RE-008, SDD 05 §5): after a one-file change, an update re-extracts only that file, reports only the
// modules whose graph rows changed, and leaves every other module's rows byte-identical.
import { readFileSync, rmSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { extract, jsonlPath } from "../src/pipeline.js";
import { FIXTURES, git, put, scratch } from "./helpers.js";

/** A repository with two modules: svc/ (Maven, Java) and web/ (npm, TypeScript). */
const twoModules = (): string =>
  scratch({ svc: join(FIXTURES, "java"), web: join(FIXTURES, "ts") }, { git: true });

const linesOf = (dir: string, prefix: string): string[] =>
  readFileSync(jsonlPath(dir), "utf8")
    .split("\n")
    .filter((l) => l.includes(`"file":"${prefix}`));

describe("incremental update", () => {
  it("re-extracts only the changed file and reports only its module", async () => {
    const dir = twoModules();
    const first = await extract(dir);
    expect(first.mode).toBe("full");
    expect(first.affectedModules).toEqual(["module:.", "module:svc", "module:web"]);
    const svcBefore = linesOf(dir, "svc/");

    const orders = join(dir, "web/src/orders.ts");
    put(
      dir,
      "web/src/orders.ts",
      readFileSync(orders, "utf8").replace("return this.load(id);", "return this.load(id + 1);"),
    );
    const second = await extract(dir);
    expect(second).toMatchObject({
      mode: "incremental",
      parsed: ["web/src/orders.ts"],
      removed: [],
      affectedModules: ["module:web"],
    });
    expect(second.diff).toEqual({ added: 0, removed: 0 }); // same rows: only an expression changed
    expect(linesOf(dir, "svc/")).toEqual(svcBefore);

    // A change that moves rows: a new method, and a call to it.
    put(
      dir,
      "web/src/orders.ts",
      `${readFileSync(orders, "utf8")}\nexport function total() {\n  return findOrder("1");\n}\n`,
    );
    const third = await extract(dir);
    expect(third.parsed).toEqual(["web/src/orders.ts"]);
    expect(third.affectedModules).toEqual(["module:web"]);
    expect(third.diff.added).toBeGreaterThan(0);
    expect(linesOf(dir, "svc/")).toEqual(svcBefore);
  });

  it("with --since, hashes only files git reports as changed; a removed file drops its rows", async () => {
    const dir = twoModules();
    await extract(dir);
    const base = git(dir, "rev-parse", "HEAD");
    rmSync(join(dir, "svc/src/main/java/com/acme/orders/store/BaseStore.java"));
    put(
      dir,
      "svc/src/main/java/com/acme/orders/Extra.java",
      "package com.acme.orders;\n\npublic class Extra {}\n",
    );
    const r = await extract(dir, { since: base });
    expect(r.parsed).toEqual(["svc/src/main/java/com/acme/orders/Extra.java"]);
    expect(r.removed).toEqual(["svc/src/main/java/com/acme/orders/store/BaseStore.java"]);
    expect(r.affectedModules).toEqual(["module:svc"]);
    const text = readFileSync(jsonlPath(dir), "utf8");
    expect(text).not.toContain("BaseStore.java");
    expect(text).toContain("symbol:svc/src/main/java/com/acme/orders/Extra.java#Extra");
    // EXTENDS OrderStore → BaseStore is gone with the file; svc's other rows stay.
    expect(text).not.toContain('"kind":"EXTENDS","from":"symbol:svc/');
    expect(text).toContain(
      "symbol:svc/src/main/java/com/acme/orders/store/OrderStore.java#OrderStore.find",
    );
  });

  it("refuses a --since that is not a commit (never passed to git as an option)", async () => {
    const dir = twoModules();
    await extract(dir);
    await expect(extract(dir, { since: "--output=/tmp/x" })).rejects.toThrow(
      "--since --output=/tmp/x is not a commit",
    );
  });

  it("a new manifest makes a new module and moves its files", async () => {
    const dir = twoModules();
    await extract(dir);
    put(dir, "web/src/package.json", '{ "name": "inner" }\n');
    const r = await extract(dir);
    expect(r.parsed).toEqual(["web/src/package.json"]);
    expect(r.affectedModules).toEqual(["module:web", "module:web/src"]);
    expect(readFileSync(jsonlPath(dir), "utf8")).toContain(
      '"from":"module:web/src","to":"file:web/src/orders.ts"',
    );
  });
});
