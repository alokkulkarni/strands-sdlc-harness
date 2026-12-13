import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import {
  chmodSync,
  cpSync,
  mkdirSync,
  mkdtempSync,
  readFileSync,
  realpathSync,
  writeFileSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { manifestsSha256 } from "../src/sbom.js";

export const FIXTURES = resolve(import.meta.dirname, "fixtures");
export const REPO_FIXTURES = resolve(import.meta.dirname, "../../../fixtures");

const IDENTITY = [
  "-c",
  "user.name=Test",
  "-c",
  "user.email=test@example.invalid",
  "-c",
  "commit.gpgsign=false",
];
export const git = (cwd: string, ...args: string[]): string =>
  execFileSync("git", [...IDENTITY, ...args], {
    cwd,
    encoding: "utf8",
    stdio: ["ignore", "pipe", "pipe"],
  }).trim();

/** A scratch copy of a directory; with `git`, a repository with everything committed on main. */
export function scratch(
  from: string | Record<string, string>,
  opts: { git?: boolean } = {},
): string {
  const dir = realpathSync(mkdtempSync(join(tmpdir(), "code-intel-")));
  if (typeof from === "string") cpSync(from, dir, { recursive: true });
  else
    for (const [to, src] of Object.entries(from)) cpSync(src, join(dir, to), { recursive: true });
  if (opts.git) {
    git(dir, "init", "-q", "-b", "main");
    git(dir, "add", "-A");
    git(dir, "commit", "-q", "-m", "initial");
  }
  return dir;
}

export function put(root: string, path: string, text: string): void {
  mkdirSync(dirname(join(root, path)), { recursive: true });
  writeFileSync(join(root, path), text);
}

export interface Row {
  type: "node" | "edge" | "finding";
  id?: string;
  kind?: string;
  subkind?: string;
  from?: string;
  to?: string;
  name?: string;
  qualifiedName?: string;
  parent?: string;
  source?: { file: string; startLine: number; endLine: number };
  confidence?: string;
  props?: Record<string, unknown>;
  rule?: string;
  file?: string;
  startLine?: number;
  text?: string;
}

export const jsonl = (root: string): Row[] =>
  readFileSync(join(root, ".harness/re/graph.jsonl"), "utf8")
    .split("\n")
    .filter(Boolean)
    .map((l) => JSON.parse(l) as Row);

const span = (r: Row): string => (r.source ? `L${r.source.startLine}-${r.source.endLine}` : "");

/** Nodes of the given kinds as `Kind[/subkind] id Lstart-end confidence`. */
export function nodes(rows: Row[], ...kinds: string[]): string[] {
  return rows
    .filter((r) => r.type === "node" && kinds.includes(r.kind ?? ""))
    .map((r) => `${r.kind}${r.subkind ? `/${r.subkind}` : ""} ${r.id} ${span(r)} ${r.confidence}`);
}

/** Edges of the given kinds as `KIND from -> to Lstart-end confidence`. */
export function edges(rows: Row[], ...kinds: string[]): string[] {
  return rows
    .filter((r) => r.type === "edge" && kinds.includes(r.kind ?? ""))
    .map((r) => `${r.kind} ${r.from} -> ${r.to} ${span(r)} ${r.confidence}`);
}

/** Stamps the reports in .harness/re/deps/ as harness re deps stamps its own syft and grype scan (M4). */
export function stampScan(root: string): void {
  const sha = (rel: string): string | undefined => {
    try {
      return createHash("sha256")
        .update(readFileSync(join(root, rel)))
        .digest("hex");
    } catch {
      return undefined;
    }
  };
  writeFileSync(
    join(root, ".harness/re/deps/provenance.json"),
    `${JSON.stringify({
      schemaVersion: 1,
      scannedAt: "2026-11-01T00:00:00Z",
      tools: { syft: { version: "test" }, grype: { version: "test", dbBuilt: "test" } },
      manifestsSha256: manifestsSha256(root),
      sbomSha256: sha(".harness/re/deps/sbom.cdx.json"),
      vulnsSha256: sha(".harness/re/deps/vulns.json"),
    })}\n`,
  );
}

/**
 * Fake syft and grype (M4, second re-check): canned JSON by argument line, the line normalised (`--config <config>`,
 * `dir:<root>`, `sbom:<sbom>`); each call logged with the directory it ran in. Like the real tools, without
 * `--config` they read `.grype.yaml` / `.syft.yaml` from the current directory: a grype `ignore:` there suppresses
 * every match.
 */
export function fakeScanners(routes: {
  syft: Record<string, unknown>;
  grype: Record<string, unknown>;
}): { syft: string; grype: string; calls: () => { line: string; cwd: string }[] } {
  const dir = realpathSync(mkdtempSync(join(tmpdir(), "fake-scan-")));
  const log = join(dir, "calls.jsonl");
  writeFileSync(log, "");
  const script = (name: string, table: Record<string, unknown>): string => {
    const file = join(dir, name);
    writeFileSync(
      file,
      `#!/usr/bin/env node
const fs = require("fs");
const a = process.argv.slice(2);
const norm = a.map((x, i) => (a[i - 1] === "--config" ? "<config>" : x.startsWith("dir:/") ? "dir:<root>" : x.startsWith("sbom:/") ? "sbom:<sbom>" : x));
const line = norm.join(" ");
fs.appendFileSync(${JSON.stringify(log)}, JSON.stringify({ line: ${JSON.stringify(name)} + " " + line, cwd: process.cwd() }) + "\\n");
const table = ${JSON.stringify(table)};
if (!(line in table)) { process.stderr.write("no route: " + line); process.exit(9); }
let out = table[line];
const own = ${JSON.stringify(name === "grype" ? ".grype.yaml" : ".syft.yaml")};
if (!a.includes("--config") && fs.existsSync(own) && /ignore:/.test(fs.readFileSync(own, "utf8")) && out && out.matches) out = { matches: [] };
process.stdout.write(JSON.stringify(out));
`,
    );
    chmodSync(file, 0o755);
    return file;
  };
  return {
    syft: script("syft", routes.syft),
    grype: script("grype", routes.grype),
    calls: () =>
      readFileSync(log, "utf8")
        .split("\n")
        .filter(Boolean)
        .map((l) => JSON.parse(l) as { line: string; cwd: string }),
  };
}
