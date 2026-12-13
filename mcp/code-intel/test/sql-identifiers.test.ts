// Quoted SQL identifiers that never close (security review of the M03 carry): the unbounded […] form made each `,`,
// `from` or `with` scan to the end of the file, quadratic up to the 1 MB cap (minutes on one file); "…" and `…` were
// already linear and stay covered here.
// Identifiers are at most 128 characters in the dialects code-intel reads, so a bounded form on one line loses none.
import { describe, expect, it } from "vitest";
import { scanDdl, scanSql } from "../src/extract/sql.js";

const LIMIT_MS = 1000;

/** The fastest of three runs, in ms: load only ever adds time. */
function fastest(f: () => unknown): number {
  let min = Infinity;
  for (let i = 0; i < 3; i++) {
    const t0 = performance.now();
    f();
    min = Math.min(min, performance.now() - t0);
  }
  return min;
}

describe("unclosed quoted identifiers stay linear", () => {
  for (const open of ["[", '"', "`"])
    for (const lead of [",", "from ", "with ", "create table "])
      it(`${JSON.stringify(lead + open)} repeated to ~500 KB`, { timeout: 20_000 }, () => {
        const text = (lead + open).repeat(Math.floor(500_000 / (lead.length + 1)));
        const ms = fastest(() => (lead === "create table " ? scanDdl(text) : scanSql(text)));
        expect(ms, `took ${Math.round(ms)} ms`).toBeLessThan(LIMIT_MS);
      });

  it("a quoted identifier of 128 characters is still read", () => {
    const name = "x".repeat(128);
    expect(scanSql(`select * from [${name}]`).map((u) => u.table)).toEqual([name]);
  });
});
