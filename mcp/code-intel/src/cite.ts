// `cite(file, start, end)` (SDD 05 §4, §9): the exact source text of a citation, for the validator's sampling
// (REQ-RE-007) and the code-intel MCP tool. Fail-closed: only the repository's own readable files (git-visible, not
// ignored, not .git/ or .harness/, no symlinks, no binaries), inside the root, with lines that exist.
import { execFileSync } from "node:child_process";
import { realpathSync } from "node:fs";
import { isAbsolute, join, posix, relative } from "node:path";
import { listPaths, readCandidate, SAFE_GIT, gitEnv } from "./repo.js";

export interface Citation {
  file: string;
  start: number;
  end: number;
}

export class CiteError extends Error {}

/** Basenames of secret or credential files, any case: never cited, even when tracked (REQ-SEC-006). Code named
 * after them (`CredentialsProvider.java`) stays citable. */
const SECRET =
  /^\.env|\.(pem|key|p12|pfx|jks|kdbx|keystore|tfstate|tfstate\.backup)$|id_(rsa|ed25519|ecdsa)|\.npmrc|\.netrc|\.pgpass|\.htpasswd|(^|[._-])credentials(\.[a-z0-9]+)?$|secrets?\.|^service-account.*\.json$/i;

/** `path/to/File.java:L120-L148` or `path:L7` (SDD 05 §9). */
export function parseCitation(s: string): Citation {
  const m = /^(.+):L(\d+)(?:-L(\d+))?$/.exec(s.trim());
  if (!m)
    throw new CiteError(`not a citation: ${s} (expected path:L<start>-L<end> or path:L<line>)`);
  const start = Number(m[2]);
  return { file: m[1] as string, start, end: m[3] === undefined ? start : Number(m[3]) };
}

export const formatCitation = (c: Citation): string =>
  c.start === c.end ? `${c.file}:L${c.start}` : `${c.file}:L${c.start}-L${c.end}`;

function eligible(root: string, file: string): boolean {
  try {
    execFileSync("git", [...SAFE_GIT, "rev-parse", "--show-toplevel"], {
      cwd: root,
      env: gitEnv(),
      stdio: "ignore",
    });
  } catch {
    return listPaths(root).includes(file); // not a repository: what extraction would read
  }
  const out = execFileSync(
    "git",
    [...SAFE_GIT, "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", file],
    {
      cwd: root,
      env: gitEnv(),
    },
  ).toString("utf8");
  return out.split("\0").includes(file);
}

/** The cited lines, exactly as in the file. */
export function cite(root: string, c: Citation): Citation & { text: string } {
  const file = c.file.replace(/^\.\//, "");
  if (
    isAbsolute(file) ||
    file.includes("\\") ||
    file.split("/").some((p) => p === ".." || p === "")
  )
    throw new CiteError(`refused: ${c.file} is not a relative path inside the repository`);
  if (SECRET.test(file.slice(file.lastIndexOf("/") + 1)))
    throw new CiteError(
      `refused: ${file} looks like a secret or credential file; cite the code that reads it instead`,
    );
  if (file.split("/").some((p) => p === ".git" || p === ".harness"))
    throw new CiteError(`refused: ${c.file} is not source (.git/ and .harness/ are never cited)`);
  if (!Number.isInteger(c.start) || !Number.isInteger(c.end) || c.start < 1 || c.end < c.start)
    throw new CiteError(`refused: lines ${c.start}-${c.end} are not a range from 1`);
  const top = realpathSync(root);
  let real: string;
  try {
    real = realpathSync(join(top, file));
  } catch {
    throw new CiteError(`refused: ${file} does not exist`);
  }
  const rel = relative(top, real).split("\\").join("/");
  if (rel !== posix.normalize(file))
    throw new CiteError(`refused: ${file} resolves outside itself (a symlink)`);
  if (!eligible(top, file))
    throw new CiteError(`refused: ${file} is ignored or not part of the repository`);
  const read = readCandidate(top, file);
  if (!("bytes" in read)) throw new CiteError(`refused: ${file}: ${read.reason}`);
  const lines = read.bytes.toString("utf8").split("\n");
  if (lines.length > 1 && lines[lines.length - 1] === "") lines.pop();
  if (c.end > lines.length)
    throw new CiteError(
      `refused: ${file} has ${lines.length} lines, the citation ends at ${c.end}`,
    );
  return { file, start: c.start, end: c.end, text: lines.slice(c.start - 1, c.end).join("\n") };
}
