// Graph files reached through a dangling link (security review of the M03 carry): existsSync follows links, so a
// committed link to a path that does not exist yet passed the lstat check and the write created its target.
import { existsSync, mkdirSync, mkdtempSync, symlinkSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { extract } from "../src/pipeline.js";
import { FIXTURES, scratch } from "./helpers.js";

describe("graph files refuse dangling links", () => {
  it.each([".gitignore", "graph.jsonl", "graph.sqlite", "graph.sqlite-journal"])(
    "%s as a dangling link is refused; nothing is created",
    async (f) => {
      const d = scratch(join(FIXTURES, "rules"), { git: true });
      const outside = mkdtempSync(join(tmpdir(), "outside-"));
      mkdirSync(join(d, ".harness/re"), { recursive: true });
      symlinkSync(join(outside, "victim"), join(d, ".harness/re", f));
      await expect(extract(d)).rejects.toThrow(`refused: .harness/re/${f} is a symlink`);
      expect(existsSync(join(outside, "victim"))).toBe(false);
    },
  );
});
