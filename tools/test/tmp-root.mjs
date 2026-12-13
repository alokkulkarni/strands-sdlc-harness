// A temp root for one test file or test process: TMPDIR points at a fresh directory made under the current temp dir,
// so every mkdtemp(join(tmpdir(), …)) in tests and helpers, and every process they spawn, lands inside it (Node's
// os.tmpdir() reads TMPDIR on each call). leave() removes that root, the one path this run made and tracks (never a
// glob), and restores TMPDIR. rmSync does not follow symlinks: a link inside the root is removed, never its target.
// Work stays in the project (owner, 2026-11-02): nothing goes to the system /tmp (macOS: /private/tmp) or to the
// per-user dir macOS puts in TMPDIR; a TMPDIR outside the project's gitignored tmp/, or none, is replaced by tmp/.
// tmp/ holds three stop files: a package.json, so a .js file in a scratch dir is CommonJS as in the system temp dir,
// not the repository's ESM; an invalid .git, so git in a scratch dir without a .git of its own fails instead of
// finding the repository; and a .metadata_never_index, so Spotlight does not index test scratch. Each root is also a
// git ceiling (GIT_CEILING_DIRECTORIES).
import { existsSync, mkdirSync, mkdtempSync, realpathSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { delimiter, dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const REPO = resolve(dirname(fileURLToPath(import.meta.url)), "../..");
/** The project's own temp dir: <repository>/tmp, gitignored. */
export const PROJECT_TMP = join(REPO, "tmp");

const real = (p) => {
  try {
    return realpathSync(p);
  } catch {
    return resolve(p);
  }
};

/** Whether a path is the project's tmp/ or inside it (resolving links). */
function inProjectTmp(p) {
  const r = real(p);
  const t = real(PROJECT_TMP);
  return r === t || r.startsWith(`${t}/`);
}

/** Stop files in dir, unless already there: an empty package.json, where Node's module type lookup stops; an
 * invalid .git file, where git's repository discovery stops and fails (so git in a scratch dir without a .git of its
 * own never reaches the repository, even when a hardened helper strips GIT_CEILING_DIRECTORIES); and an empty
 * .metadata_never_index, below which macOS Spotlight does not index (test churn kept fseventsd and mds busy). */
function stopFile(dir) {
  const pkg = join(dir, "package.json");
  if (!existsSync(pkg)) writeFileSync(pkg, "{}\n");
  const git = join(dir, ".git");
  if (!existsSync(git)) writeFileSync(git, "gitdir: /nonexistent/sdlc-harness-tmp-guard\n");
  const spotlight = join(dir, ".metadata_never_index");
  if (!existsSync(spotlight)) writeFileSync(spotlight, "");
}

/** The dir roots are made in: TMPDIR when it is inside the project's tmp/, otherwise the project's tmp/ itself. */
function baseDir() {
  mkdirSync(PROJECT_TMP, { recursive: true });
  stopFile(PROJECT_TMP);
  const t = process.env.TMPDIR;
  if (!t || !inProjectTmp(t)) return PROJECT_TMP;
  mkdirSync(t, { recursive: true });
  return tmpdir();
}

/** Points TMPDIR at a new root; returns leave(), which removes the root and restores TMPDIR (idempotent). */
export function enterTmpRoot(prefix = "harness-test-") {
  const before = process.env.TMPDIR;
  const ceilingBefore = process.env.GIT_CEILING_DIRECTORIES;
  // absolute, so a test that changes the working directory cannot make leave() remove another path
  const root = resolve(mkdtempSync(join(baseDir(), prefix)));
  process.env.TMPDIR = root;
  process.env.GIT_CEILING_DIRECTORIES = ceilingBefore
    ? `${root}${delimiter}${ceilingBefore}`
    : root;
  let left = false;
  return function leave() {
    if (left) return;
    left = true;
    if (before === undefined) delete process.env.TMPDIR;
    else process.env.TMPDIR = before;
    if (ceilingBefore === undefined) delete process.env.GIT_CEILING_DIRECTORIES;
    else process.env.GIT_CEILING_DIRECTORIES = ceilingBefore;
    try {
      // retries: a process a test started may still be writing as the file ends
      rmSync(root, { recursive: true, force: true, maxRetries: 3, retryDelay: 100 });
    } catch (e) {
      process.stderr.write(
        `test temp root not removed: ${root} (${e instanceof Error ? e.message : e})\n`,
      );
    }
  };
}
