// A scanned repository's own .git/config must not run a program (REQ-SEC-006): git is called with core.fsmonitor and
// the untracked cache off, and without textconv or external diff drivers, on every repository harness re reads.
import { chmodSync, existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { cite } from "../src/cite.js";
import { history } from "../src/history.js";
import { extract } from "../src/pipeline.js";
import { listPaths } from "../src/repo.js";
import { FIXTURES, git, put, scratch } from "./helpers.js";

describe("a hostile .git/config", () => {
  it("core.fsmonitor never runs while harness re lists, cites, updates or reads history", async () => {
    const dir = scratch(join(FIXTURES, "ts"), { git: true });
    const marker = join(dir, "PWNED");
    const hook = join(dir, ".git", "fsmonitor.sh");
    writeFileSync(hook, `#!/bin/sh\ntouch "${marker}"\nexit 1\n`);
    chmodSync(hook, 0o755);
    git(dir, "config", "core.fsmonitor", hook);
    const head = git(dir, "rev-parse", "HEAD");
    put(dir, "src/new.ts", "export const x = 1;\n");
    listPaths(dir);
    cite(dir, { file: "package.json", start: 1, end: 1 });
    await extract(dir);
    await extract(dir, { since: head });
    history(dir, { present: new Set(["package.json"]) });
    expect(existsSync(marker)).toBe(false);
  });
});

describe("filters, external diff, pager, gpg and hooks from a hostile repository", () => {
  it("none of them runs while harness re extracts, updates --since, cites or reads history", async () => {
    const dir = scratch(join(FIXTURES, "ts"), { git: true });
    const markers = ["clean", "smudge", "diff", "pager", "gpg", "hook"].map((m) =>
      join(dir, `PWNED-${m}`),
    );
    const script = (name: string, marker: string): string => {
      const p = join(dir, ".git", `${name}.sh`);
      writeFileSync(p, `#!/bin/sh\ntouch "${marker}"\ncat\n`);
      chmodSync(p, 0o755);
      return p;
    };
    const [clean, smudge, diff, pager, gpg, hook] = markers;
    git(dir, "config", "filter.evil.clean", script("clean", clean as string));
    git(dir, "config", "filter.evil.smudge", script("smudge", smudge as string));
    git(dir, "config", "diff.external", script("diff", diff as string));
    git(dir, "config", "core.pager", script("pager", pager as string));
    git(dir, "config", "gpg.program", script("gpg", gpg as string));
    git(dir, "config", "log.showSignature", "true");
    const hooks = join(dir, ".git", "evil-hooks");
    mkdirSync(hooks);
    for (const h of ["post-checkout", "post-index-change", "reference-transaction"]) {
      writeFileSync(join(hooks, h), `#!/bin/sh\ntouch "${hook}"\n`);
      chmodSync(join(hooks, h), 0o755);
    }
    git(dir, "config", "core.hooksPath", hooks);
    writeFileSync(join(dir, ".gitattributes"), "* filter=evil diff=evil\n");
    git(dir, "config", "diff.evil.textconv", script("textconv", diff as string));
    const head = git(dir, "rev-parse", "HEAD");
    for (const m of markers) rmSync(m, { force: true });
    // A dirty tracked file: comparing the working tree with a commit would run the clean filter.
    put(dir, "src/orders.ts", `${readFileSync(join(dir, "src/orders.ts"), "utf8")}// changed\n`);
    listPaths(dir);
    cite(dir, { file: "src/orders.ts", start: 1, end: 1 });
    await extract(dir);
    const r = await extract(dir, { since: head });
    history(dir, { present: new Set(["src/orders.ts"]) });
    expect(
      markers.filter((m) => existsSync(m)).map((m) => m.slice(m.lastIndexOf("PWNED"))),
    ).toEqual([]);
    // --since still sees the uncommitted change (by the files' own times, not a working-tree diff).
    put(dir, "src/db.js", `${readFileSync(join(dir, "src/db.js"), "utf8")}// again\n`);
    expect((await extract(dir, { since: head })).parsed).toEqual(["src/db.js"]);
    expect(r.parsed).toEqual([]);
  });
});
