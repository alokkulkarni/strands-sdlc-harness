// E3 (SDD 05 §2–§3): `git log --numstat` → churn, hotspots (churn × complexity), ownership and change coupling.
// Authors are git's mailmap-aware names (%aN); no e-mail addresses are kept.
import { execFileSync } from "node:child_process";
import { SAFE_GIT, gitEnv } from "./repo.js";

export interface FileHistory {
  path: string;
  commits: number;
  added: number;
  deleted: number;
  authors: number;
  /** The author with most commits to the file (ties: alphabetical). */
  owner: string;
}

export interface History {
  head: string | null;
  commits: number;
  files: FileHistory[];
  /** commits × complexity (decision points from the graph), highest first; files without complexity are left out. */
  hotspots: { path: string; commits: number; churn: number; complexity: number; score: number }[];
  ownership: { module: string; owners: { author: string; commits: number; share: number }[] }[];
  /** Files changed together in at least `minTogether` commits; degree = together / the fewer commits of the two. */
  coupling: { a: string; b: string; together: number; degree: number }[];
}

export interface HistoryOptions {
  /** Only files that exist now count. */
  present: ReadonlySet<string>;
  complexity?: ReadonlyMap<string, number>;
  moduleOf?: (path: string) => string;
  top?: number;
  /** Commits touching more files than this (bulk renames, formatting) are left out of coupling. */
  maxFilesPerCommit?: number;
  minTogether?: number;
}

const round = (n: number): number => Math.round(n * 100) / 100;

function log(root: string): {
  head: string | null;
  commits: { author: string; files: { path: string; added: number; deleted: number }[] }[];
} {
  let head: string | null = null;
  try {
    head = execFileSync("git", [...SAFE_GIT, "rev-parse", "HEAD"], {
      cwd: root,
      env: gitEnv(),
      stdio: ["ignore", "pipe", "ignore"],
    })
      .toString()
      .trim();
  } catch {
    return { head, commits: [] }; // not a repository, or no commits yet
  }
  const out = execFileSync(
    "git",
    [
      ...SAFE_GIT,
      "log",
      "--no-merges",
      "--no-renames",
      "--no-textconv",
      "--no-ext-diff",
      "--no-show-signature",
      "--numstat",
      "--format=%x1e%H%x1f%aN",
    ],
    {
      cwd: root,
      env: gitEnv(),
      maxBuffer: 1 << 30,
    },
  ).toString("utf8");
  const commits = out
    .split("\x1e")
    .filter(Boolean)
    .map((rec) => {
      const [first = "", ...rest] = rec.split("\n");
      const author = first.split("\x1f")[1] ?? "";
      const files = rest
        .map((l) => /^(-|\d+)\t(-|\d+)\t(.+)$/.exec(l))
        .filter((m): m is RegExpExecArray => m !== null)
        .map((m) => ({
          path: m[3] as string,
          added: Number(m[1]) || 0,
          deleted: Number(m[2]) || 0,
        }));
      return { author, files };
    });
  return { head, commits };
}

export function history(root: string, o: HistoryOptions): History {
  const top = o.top ?? 20;
  const { head, commits } = log(root);
  const files = new Map<
    string,
    { commits: number; added: number; deleted: number; authors: Map<string, number> }
  >();
  const owners = new Map<string, Map<string, number>>();
  const pairs = new Map<string, number>();
  for (const c of commits) {
    const touched = [
      ...new Set(c.files.filter((f) => o.present.has(f.path)).map((f) => f.path)),
    ].sort();
    for (const f of c.files) {
      if (!o.present.has(f.path)) continue;
      const h = files.get(f.path) ?? {
        commits: 0,
        added: 0,
        deleted: 0,
        authors: new Map<string, number>(),
      };
      h.added += f.added;
      h.deleted += f.deleted;
      files.set(f.path, h);
    }
    for (const p of touched) {
      const h = files.get(p);
      if (!h) continue;
      h.commits++;
      h.authors.set(c.author, (h.authors.get(c.author) ?? 0) + 1);
    }
    if (o.moduleOf) {
      const mods = new Set(touched.map((p) => (o.moduleOf as (p: string) => string)(p)));
      for (const m of mods) {
        const a = owners.get(m) ?? new Map<string, number>();
        a.set(c.author, (a.get(c.author) ?? 0) + 1);
        owners.set(m, a);
      }
    }
    if (touched.length > 1 && touched.length <= (o.maxFilesPerCommit ?? 50))
      for (let i = 0; i < touched.length; i++)
        for (let j = i + 1; j < touched.length; j++) {
          const k = `${touched[i]}\0${touched[j]}`;
          pairs.set(k, (pairs.get(k) ?? 0) + 1);
        }
  }
  const ranked = (m: Map<string, number>): [string, number][] =>
    [...m].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  const fileRows: FileHistory[] = [...files]
    .map(([path, h]) => ({
      path,
      commits: h.commits,
      added: h.added,
      deleted: h.deleted,
      authors: h.authors.size,
      owner: ranked(h.authors)[0]?.[0] ?? "",
    }))
    .sort((a, b) => a.path.localeCompare(b.path));
  const hotspots = fileRows
    .map((f) => {
      const complexity = o.complexity?.get(f.path) ?? 0;
      return {
        path: f.path,
        commits: f.commits,
        churn: f.added + f.deleted,
        complexity,
        score: f.commits * complexity,
      };
    })
    .filter((h) => h.score > 0)
    .sort((a, b) => b.score - a.score || b.churn - a.churn || a.path.localeCompare(b.path))
    .slice(0, top);
  const ownership = [...owners]
    .map(([module, a]) => {
      const total = [...a.values()].reduce((s, n) => s + n, 0);
      return {
        module,
        owners: ranked(a)
          .slice(0, 5)
          .map(([author, n]) => ({ author, commits: n, share: round(n / total) })),
      };
    })
    .sort((a, b) => a.module.localeCompare(b.module));
  const coupling = [...pairs]
    .filter(([, n]) => n >= (o.minTogether ?? 2))
    .map(([k, together]) => {
      const [a = "", b = ""] = k.split("\0");
      const fewer = Math.min(files.get(a)?.commits ?? together, files.get(b)?.commits ?? together);
      return { a, b, together, degree: round(together / fewer) };
    })
    .sort(
      (x, y) =>
        y.together - x.together ||
        y.degree - x.degree ||
        x.a.localeCompare(y.a) ||
        x.b.localeCompare(y.b),
    )
    .slice(0, top * 2);
  return { head, commits: commits.length, files: fileRows, hotspots, ownership, coupling };
}
