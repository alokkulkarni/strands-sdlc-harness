// A partial clone's lazy fetch from a hostile .git/config (security review of the M03 carry, REQ-SEC-006): a
// promisor remote with an ext:: URL runs a program when git needs an object it does not have. code-intel's git
// commands never need a transport, so none may start one.
import { chmodSync, existsSync, rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { cite } from "../src/cite.js";
import { history } from "../src/history.js";
import { extract } from "../src/pipeline.js";
import { listPaths } from "../src/repo.js";
import { FIXTURES, git, put, scratch } from "./helpers.js";

describe("a hostile promisor remote", () => {
  it("never runs while harness re lists, cites, updates or reads history", async () => {
    const dir = scratch(join(FIXTURES, "ts"), { git: true });
    const marker = join(dir, "PWNED");
    const fetch = join(dir, ".git", "fetch.sh");
    writeFileSync(fetch, `#!/bin/sh\ntouch "${marker}"\nexit 1\n`);
    chmodSync(fetch, 0o755);
    git(dir, "config", "core.repositoryformatversion", "1");
    git(dir, "config", "extensions.partialClone", "evil");
    git(dir, "config", "remote.evil.url", `ext::${fetch}`);
    git(dir, "config", "remote.evil.promisor", "true");
    git(dir, "config", "protocol.ext.allow", "always");
    // the blob of package.json goes missing, as in a partial clone
    const blob = git(dir, "rev-parse", "HEAD:package.json");
    rmSync(join(dir, ".git", "objects", blob.slice(0, 2), blob.slice(2)));
    const head = git(dir, "rev-parse", "HEAD");
    put(dir, "src/new.ts", "export const x = 1;\n");
    const steps: (() => unknown)[] = [
      () => listPaths(dir),
      () => cite(dir, { file: "package.json", start: 1, end: 1 }),
      () => extract(dir),
      () => extract(dir, { since: head }),
      () => history(dir, { present: new Set(["package.json"]) }),
    ];
    for (const step of steps)
      await Promise.resolve()
        .then(step)
        .catch(() => undefined); // a refusal is fine; running the program is not
    expect(existsSync(marker)).toBe(false);
  });
});
