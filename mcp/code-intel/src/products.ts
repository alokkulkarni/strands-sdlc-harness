// The agents' JSON work products under .harness/re/ (the rule register, the UI inventory, …) and the reports harness
// writes beside them live in the scanned repository: read them as untrusted input (REQ-SEC-006, rule e2) — no
// symlink on the way, a regular file, a size cap, valid JSON — and write them only where no link is on the way (a
// committed link would otherwise send a write anywhere on the machine). Missing products say what produces them.
import {
  closeSync,
  lstatSync,
  mkdirSync,
  openSync,
  readSync,
  rmSync,
  writeFileSync,
} from "node:fs";
import { dirname, join } from "node:path";
import { RE_DIR } from "./pipeline.js";

export const PRODUCT_BYTES = 4 * 1024 * 1024;

export class ProductError extends Error {}

const enoent = (err: unknown): boolean => (err as NodeJS.ErrnoException).code === "ENOENT";

/**
 * Walks `rel` (repository-relative, `/`-separated) from the root, refusing a link at any step. Returns whether
 * every component exists; with `create`, missing directories are made (and every component must be one).
 */
function walk(root: string, rel: string, create: boolean): boolean {
  let at = root;
  let shown = "";
  for (const part of rel.split("/").filter((p) => p && p !== ".")) {
    at = join(at, part);
    shown = shown ? `${shown}/${part}` : part;
    try {
      const st = lstatSync(at);
      if (st.isSymbolicLink()) throw new ProductError(`refused: ${shown} is a symlink`);
      if (create && !st.isDirectory())
        throw new ProductError(`refused: ${shown} is not a directory`);
    } catch (err) {
      if (!enoent(err)) throw err;
      if (!create) return false;
      mkdirSync(at);
    }
  }
  return true;
}

/** Makes the repository-relative directory, refusing a link on the way. */
export function safeDir(root: string, rel: string): string {
  walk(root, rel, true);
  return join(root, rel);
}

/** Writes a repository-relative file, refusing a link on the way or at the file itself. */
export function safeWrite(root: string, rel: string, data: string | Buffer): void {
  safeDir(root, dirname(rel));
  const path = join(root, rel);
  try {
    if (lstatSync(path).isSymbolicLink()) throw new ProductError(`refused: ${rel} is a symlink`);
  } catch (err) {
    if (!enoent(err)) throw err;
  }
  writeFileSync(path, data);
}

/** Removes a repository-relative file if it is a plain file (a link or directory on the way is refused). */
export function safeRemove(root: string, rel: string): void {
  if (!walk(root, dirname(rel), false)) return;
  const path = join(root, rel);
  try {
    const st = lstatSync(path);
    if (st.isSymbolicLink() || !st.isFile())
      throw new ProductError(`refused: ${rel} is not a plain file`);
  } catch (err) {
    if (enoent(err)) return;
    throw err;
  }
  rmSync(path);
}

/** Whether a repository-relative path is a plain file reached without a link. */
export function plainFile(root: string, rel: string): boolean {
  try {
    if (!walk(root, dirname(rel), false)) return false;
    const st = lstatSync(join(root, rel));
    return st.isFile() && !st.isSymbolicLink();
  } catch {
    return false;
  }
}

/** A repository-relative JSON file, parsed, or undefined when absent (and `absent` is not given). */
export function readJsonFile(
  root: string,
  rel: string,
  absent?: string,
  max = PRODUCT_BYTES,
): unknown {
  if (!walk(root, rel, false)) {
    if (absent) throw new ProductError(absent);
    return undefined;
  }
  const path = join(root, rel);
  const st = lstatSync(path);
  if (!st.isFile()) throw new ProductError(`${rel} is not a regular file`);
  if (st.size > max) throw new ProductError(`${rel} is over ${max} bytes`);
  const buf = Buffer.alloc(st.size);
  const fd = openSync(path, "r");
  try {
    readSync(fd, buf, 0, st.size, 0);
  } finally {
    closeSync(fd);
  }
  try {
    return JSON.parse(buf.toString("utf8"));
  } catch {
    throw new ProductError(`${rel} is not valid JSON`);
  }
}

/** `.harness/re/<rel>` parsed, or undefined when absent (and `absent` is not given); at most `max` bytes. */
export function readProduct(
  root: string,
  rel: string,
  absent?: string,
  max = PRODUCT_BYTES,
): unknown {
  return readJsonFile(root, `${RE_DIR}/${rel}`, absent, max);
}

/** Writes `.harness/re/<rel>`, refusing links. */
export const writeProduct = (root: string, rel: string, data: string | Buffer): void =>
  safeWrite(root, `${RE_DIR}/${rel}`, data);
