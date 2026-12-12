// E3 history (SDD 05 §3; REQ-RE-001's "hotspots from git history"): churn, hotspots (commits × complexity),
// ownership by module and change coupling, from git log --numstat.
import { describe, expect, it } from "vitest";
import { history } from "../src/history.js";
import { git, put, scratch } from "./helpers.js";

const as = (dir: string, author: string, message: string): void => {
  git(dir, "add", "-A");
  git(dir, "-c", `user.name=${author}`, "commit", "-q", "-m", message);
};

describe("history", () => {
  it("counts commits, churn and authors per file; ranks hotspots; finds owners and coupling", () => {
    const dir = scratch({});
    git(dir, "init", "-q", "-b", "main");
    put(dir, "svc/A.java", "a\n");
    put(dir, "svc/B.java", "b\n");
    put(dir, "web/x.ts", "x\n");
    as(dir, "Ada", "one");
    put(dir, "svc/A.java", "a\na2\n");
    put(dir, "svc/B.java", "b\nb2\n");
    as(dir, "Ada", "two");
    put(dir, "svc/A.java", "a3\n");
    put(dir, "svc/B.java", "b3\n");
    put(dir, "gone.txt", "g\n");
    as(dir, "Grace", "three");
    const modules: Record<string, string> = { svc: "module:svc", web: "module:web" };
    const h = history(dir, {
      present: new Set(["svc/A.java", "svc/B.java", "web/x.ts"]),
      complexity: new Map([
        ["svc/A.java", 5],
        ["svc/B.java", 2],
      ]),
      moduleOf: (p) => modules[p.split("/")[0] ?? ""] ?? "module:.",
    });
    expect(h.commits).toBe(3);
    expect(h.head).toMatch(/^[0-9a-f]{40}$/);
    expect(h.files).toEqual([
      { path: "svc/A.java", commits: 3, added: 3, deleted: 2, authors: 2, owner: "Ada" },
      { path: "svc/B.java", commits: 3, added: 3, deleted: 2, authors: 2, owner: "Ada" },
      { path: "web/x.ts", commits: 1, added: 1, deleted: 0, authors: 1, owner: "Ada" },
    ]);
    expect(h.hotspots).toEqual([
      { path: "svc/A.java", commits: 3, churn: 5, complexity: 5, score: 15 },
      { path: "svc/B.java", commits: 3, churn: 5, complexity: 2, score: 6 },
    ]);
    expect(h.ownership).toEqual([
      {
        module: "module:svc",
        owners: [
          { author: "Ada", commits: 2, share: 0.67 },
          { author: "Grace", commits: 1, share: 0.33 },
        ],
      },
      { module: "module:web", owners: [{ author: "Ada", commits: 1, share: 1 }] },
    ]);
    expect(h.coupling).toEqual([{ a: "svc/A.java", b: "svc/B.java", together: 3, degree: 1 }]);
    // Bulk commits stay out of coupling.
    expect(
      history(dir, { present: new Set(["svc/A.java", "svc/B.java"]), maxFilesPerCommit: 1 })
        .coupling,
    ).toEqual([]);
  });

  it("is empty outside a repository or before the first commit", () => {
    const plain = scratch({});
    expect(history(plain, { present: new Set() })).toEqual({
      head: null,
      commits: 0,
      files: [],
      hotspots: [],
      ownership: [],
      coupling: [],
    });
    git(plain, "init", "-q", "-b", "main");
    expect(history(plain, { present: new Set() }).commits).toBe(0);
  });
});
