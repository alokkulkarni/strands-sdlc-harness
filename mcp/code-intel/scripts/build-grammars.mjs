#!/usr/bin/env node
// Builds the grammar WASMs that npm does not publish in a form web-tree-sitter 0.27 loads (Kotlin, Swift, Dart) from
// the grammars' own npm releases, with a pinned tree-sitter CLI, into ../grammars/, and writes grammars/SHA256SUMS.
// The build is reproducible (same bytes on every run), so `--check` rebuilds into a temporary directory and compares
// with the committed sums. Needs network (npm, and the CLI downloads wasi-sdk 34 and binaryen 132 on first use).
//
// Usage (repo root): node packages/code-intel-mcp/scripts/build-grammars.mjs [--check]
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import {
  cpSync,
  mkdirSync,
  mkdtempSync,
  readFileSync,
  readdirSync,
  rmSync,
  writeFileSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

export const CLI = "tree-sitter-cli@0.27.1";
/** language → the npm release whose src/parser.c is compiled. */
export const SOURCES = {
  kotlin: "@tree-sitter-grammars/tree-sitter-kotlin@1.1.0",
  swift: "tree-sitter-swift@0.7.1",
  dart: "tree-sitter-dart@1.0.0",
};

const out = join(dirname(fileURLToPath(import.meta.url)), "../grammars");
const check = process.argv.includes("--check");
const work = mkdtempSync(join(tmpdir(), "grammars-"));
const run = (cmd, args, cwd) =>
  execFileSync(cmd, args, { cwd, stdio: ["ignore", "pipe", "inherit"], encoding: "utf8" });
const sha = (file) => createHash("sha256").update(readFileSync(file)).digest("hex");

try {
  run("npm", ["install", "--silent", "--no-save", "--prefix", join(work, "cli"), CLI], work);
  const ts = join(work, "cli/node_modules/.bin/tree-sitter");
  const target = check ? join(work, "out") : out;
  mkdirSync(target, { recursive: true });
  for (const [lang, pkg] of Object.entries(SOURCES)) {
    const dir = join(work, lang);
    mkdirSync(dir);
    const tgz = run("npm", ["pack", "--silent", pkg], dir).trim().split("\n").pop();
    run("tar", ["xzf", tgz], dir);
    run(
      ts,
      ["build", "--wasm", "-o", join(target, `tree-sitter-${lang}.wasm`), "."],
      join(dir, "package"),
    );
    if (!check) cpSync(join(dir, "package/LICENSE"), join(out, `LICENSE-${lang}`));
  }
  const sums = readdirSync(target)
    .filter((f) => f.endsWith(".wasm"))
    .sort()
    .map((f) => `${sha(join(target, f))}  ${f}`)
    .join("\n");
  if (check) {
    const committed = readFileSync(join(out, "SHA256SUMS"), "utf8")
      .split("\n")
      .filter((l) => l.endsWith(".wasm"))
      .join("\n");
    if (committed !== sums) {
      console.error(`grammars differ from SHA256SUMS:\n${sums}`);
      process.exit(1);
    }
    console.log("grammars: rebuilt WASMs match SHA256SUMS");
  } else {
    const licences = readdirSync(out)
      .filter((f) => f.startsWith("LICENSE-"))
      .sort();
    writeFileSync(
      join(out, "SHA256SUMS"),
      `${sums}\n${licences.map((f) => `${sha(join(out, f))}  ${f}`).join("\n")}\n`,
    );
    console.log(`grammars: built ${Object.keys(SOURCES).join(", ")} into ${out}`);
  }
} finally {
  rmSync(work, { recursive: true, force: true });
}
