// Licences and CVEs for the libraries level (REQ-RE-003, SDD 05 §3). `harness re deps` runs syft (CycloneDX) and
// grype itself when they are on PATH — fixed arguments, the harness's own --config (no repository .syft.yaml or
// .grype.yaml), outside the repository, the absolute scan root after `--` — and stamps the run in deps/provenance.json: each tool's version, grype's database date, the manifests'
// hash and each report's hash (M4). Only a stamped report is joined to the declared libraries, by name (group:name for
// Maven, group/name for scoped npm) and by version when the manifest pins one; a report without a matching stamp is
// "unverified, supplied file" and is not used, never shown as a clean scan; a stamped scan whose manifests have since
// changed is stale (the dependency-analyst's done-when fails on it; gate verify checks it). Reports are still read as
// untrusted, bounded products. Residual: the stamp is a repository file like the reports — an agent that writes both
// consistently by hand is held by spec-integrity's deny on deps/ for agents' file tools, not by the stamp.
import { execFile } from "node:child_process";
import { createHash } from "node:crypto";
import { lstatSync, mkdtempSync, readFileSync, realpathSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { basename, join } from "node:path";
import { promisify } from "node:util";
import type { Library } from "./manifests.js";
import { ProductError, plainFile, readProduct, writeProduct } from "./products.js";
import { RE_DIR } from "./pipeline.js";
import { listPaths, manifestSystem } from "./repo.js";

export const SBOM = "deps/sbom.cdx.json";
export const VULNS = "deps/vulns.json";
export const PROVENANCE = "deps/provenance.json";
/** SBOMs and grype reports of large repositories run to tens of MB. */
const REPORT_BYTES = 32 * 1024 * 1024;
const MAX_ITEMS = 100_000;

export type LibraryRow = Library & {
  licences?: string[];
  resolvedVersion?: string;
  vulnerabilities?: { id: string; severity: string }[];
};

export interface ScanStatus {
  /** verified: stamped and current; stale: stamped, manifests changed since; unverified: a report without a matching
   * stamp; none: no report. */
  status: "verified" | "stale" | "unverified" | "none";
  reason?: string;
  provenance?: Provenance;
}

export interface Provenance {
  schemaVersion: 1;
  scannedAt: string;
  /** Which configuration the tools ran with (never the repository's own). */
  config?: string;
  tools: { syft: { version: string }; grype: { version: string; dbBuilt: string } };
  manifestsSha256: string;
  sbomSha256?: string;
  vulnsSha256?: string;
}

export interface Enrichment {
  libraries: LibraryRow[];
  licencesFrom: string | null;
  vulnerabilitiesFrom: string | null;
  scan: { status: ScanStatus["status"]; reason?: string };
  skipped: { path: string; reason: string }[];
}

/** Lock files a scan reads besides the manifests: a change to any makes the scan stale. */
const LOCKS = new Set([
  "package-lock.json",
  "npm-shrinkwrap.json",
  "pnpm-lock.yaml",
  "yarn.lock",
  "gradle.lockfile",
  "pubspec.lock",
  "packages.lock.json",
  "Package.resolved",
  "Podfile.lock",
  "Cargo.lock",
  "go.sum",
  "poetry.lock",
  "Gemfile.lock",
]);

const sha256 = (b: Buffer | string): string => createHash("sha256").update(b).digest("hex");

/** sha256 over every manifest and lock file (path and bytes, in path order): what a scan describes. */
export function manifestsSha256(root: string): string {
  const h = createHash("sha256");
  for (const p of listPaths(root).filter((x) => manifestSystem(x) || LOCKS.has(basename(x)))) {
    let bytes: Buffer;
    try {
      const st = lstatSync(join(root, p));
      if (!st.isFile() || st.size > REPORT_BYTES) continue;
      bytes = readFileSync(join(root, p));
    } catch {
      continue;
    }
    h.update(`${p}\0${bytes.length}\0`).update(bytes);
  }
  return h.digest("hex");
}

/** A report's sha256, or undefined when it is absent or not a plain file within the cap. */
function reportSha(root: string, rel: string): string | undefined {
  const at = `${RE_DIR}/${rel}`;
  if (!plainFile(root, at)) return undefined;
  if (lstatSync(join(root, at)).size > REPORT_BYTES) return undefined;
  return sha256(readFileSync(join(root, at)));
}

const str = (v: unknown, max = 200): string | undefined =>
  typeof v === "string" && v.length <= max ? v : undefined;

/** A nested value of untrusted JSON. */
const at = (v: unknown, ...keys: string[]): unknown =>
  keys.reduce<unknown>(
    (o, k) => (o && typeof o === "object" ? (o as Record<string, unknown>)[k] : undefined),
    v,
  );

function readProvenance(root: string): Provenance | undefined {
  let p: unknown;
  try {
    p = readProduct(root, PROVENANCE);
  } catch {
    return undefined;
  }
  const syft = str(at(p, "tools", "syft", "version"));
  const grype = str(at(p, "tools", "grype", "version"));
  const db = str(at(p, "tools", "grype", "dbBuilt"));
  const manifests = str(at(p, "manifestsSha256"), 64);
  if (at(p, "schemaVersion") !== 1 || !syft || !grype || !db || !manifests) return undefined;
  const sbom = str(at(p, "sbomSha256"), 64);
  const vulns = str(at(p, "vulnsSha256"), 64);
  return {
    schemaVersion: 1,
    scannedAt: str(at(p, "scannedAt")) ?? "",
    tools: { syft: { version: syft }, grype: { version: grype, dbBuilt: db } },
    manifestsSha256: manifests,
    ...(sbom ? { sbomSha256: sbom } : {}),
    ...(vulns ? { vulnsSha256: vulns } : {}),
  };
}

/** Whether the reports in deps/ are the harness's own current scan (gate verify and runDeps read this). */
export function scanStatus(root: string): ScanStatus {
  const sbom = reportSha(root, SBOM);
  const vulns = reportSha(root, VULNS);
  if (!sbom && !vulns) return { status: "none" };
  const p = readProvenance(root);
  if (!p || p.sbomSha256 !== sbom || p.vulnsSha256 !== vulns)
    return {
      status: "unverified",
      reason:
        "a report in .harness/re/deps/ has no matching stamp (provenance.json): only the scan harness re deps runs is used",
    };
  if (p.manifestsSha256 !== manifestsSha256(root))
    return {
      status: "stale",
      reason:
        "the manifests changed since the scan: run harness re deps with syft and grype on PATH",
      provenance: p,
    };
  return { status: "verified", provenance: p };
}

const run = promisify(execFile);
const RUN = { maxBuffer: 256 * 1024 * 1024, timeout: 30 * 60 * 1000 };
/** The configuration syft and grype run with: theirs only (no update checks). Passed with --config, which turns off
 * their search for .syft.yaml / .grype.yaml (and .syft/config.yaml, .grype/config.yaml) in the current directory:
 * anchore/fangs, which both use, "only include files in search paths if direct configuration not specified". */
const HARNESS_CONFIG =
  "# sdlc-harness: the scan's own configuration; no repository configuration is read\ncheck-for-app-update: false\n";
export const SCAN_CONFIG =
  "harness-owned (--config, no repository .syft.yaml or .grype.yaml read; run outside the repository)";

/**
 * Runs syft and grype with fixed arguments (`SYFT`/`GRYPE` or the names on PATH; the scan root `.` after `--`, the
 * cwd the repository) and stamps the run. Without either tool nothing is scanned and the reason is returned.
 */
export async function scanDependencies(
  root: string,
  o: { syft?: string; grype?: string } = {},
): Promise<{ ran: boolean; reason?: string; written?: string[] }> {
  const syft = o.syft ?? (process.env["SYFT"] || "syft");
  const grype = o.grype ?? (process.env["GRYPE"] || "grype");
  const top = realpathSync(root);
  let away = "";
  let config = "";
  const exec = async (bin: string, args: string[], name: string): Promise<string> => {
    try {
      return (await run(bin, args, { cwd: away, ...RUN })).stdout.toString();
    } catch (err) {
      const e = err as NodeJS.ErrnoException & { stderr?: string };
      if (e.code === "ENOENT") throw new ScanMissing(`${name} was not found (${bin})`);
      throw new ProductError(
        `${name} ${args[0]} failed: ${
          String(e.stderr ?? e.message)
            .trim()
            .split("\n")
            .pop() ?? ""
        }`,
      );
    }
  };
  const json = (text: string, what: string): Record<string, unknown> => {
    try {
      const v = JSON.parse(text) as unknown;
      if (v && typeof v === "object" && !Array.isArray(v)) return v as Record<string, unknown>;
    } catch {
      // reported below
    }
    throw new ProductError(`${what} did not print JSON`);
  };
  try {
    away = mkdtempSync(join(tmpdir(), "harness-scan-"));
    config = join(away, "harness-scan.yaml");
    writeFileSync(config, HARNESS_CONFIG);
    const syftVersion = str(
      json(await exec(syft, ["version", "-o", "json"], "syft"), "syft version")["version"],
    );
    const sbom = await exec(
      syft,
      [
        "scan",
        "--config",
        config,
        "--quiet",
        "--output",
        "cyclonedx-json",
        "--exclude",
        "./.harness/**",
        "--",
        `dir:${top}`,
      ],
      "syft",
    );
    json(sbom, "syft scan");
    writeProduct(root, SBOM, sbom);
    const grypeVersion = str(
      json(await exec(grype, ["version", "-o", "json"], "grype"), "grype version")["version"],
    );
    const db = json(
      await exec(grype, ["db", "status", "--config", config, "-o", "json"], "grype"),
      "grype db status",
    );
    const dbBuilt = str(db["built"]) ?? str(db["Built"]) ?? "unknown";
    const vulns = await exec(
      grype,
      ["--config", config, "--quiet", "--output", "json", "--", `sbom:${join(top, RE_DIR, SBOM)}`],
      "grype",
    );
    json(vulns, "grype");
    writeProduct(root, VULNS, vulns);
    const stamp: Provenance = {
      schemaVersion: 1,
      scannedAt: new Date().toISOString(),
      config: SCAN_CONFIG,
      tools: {
        syft: { version: syftVersion ?? "unknown" },
        grype: { version: grypeVersion ?? "unknown", dbBuilt },
      },
      manifestsSha256: manifestsSha256(root),
      sbomSha256: sha256(sbom),
      vulnsSha256: sha256(vulns),
    };
    writeProduct(root, PROVENANCE, `${JSON.stringify(stamp, null, 2)}\n`);
    return { ran: true, written: [SBOM, VULNS, PROVENANCE].map((r) => `${RE_DIR}/${r}`) };
  } catch (err) {
    if (err instanceof ScanMissing)
      return { ran: false, reason: `${err.message}: licences and CVEs were not scanned` };
    // A tool that fails leaves no stamp: what it wrote reads as unverified, never as a clean scan.
    if (err instanceof ProductError) return { ran: false, reason: err.message };
    throw err;
  } finally {
    // created inside the try, so a failed write cannot leave the directory behind
    if (away) rmSync(away, { recursive: true, force: true });
  }
}

class ScanMissing extends Error {}

const s = (v: unknown): string | undefined =>
  typeof v === "string" && v.length <= 512 ? v : undefined;
const keys = (name: string, group?: string): string[] =>
  [name, ...(group ? [`${group}:${name}`, `${group}/${name}`] : [])].map((k) => k.toLowerCase());
const bare = (v: string | null): string | null => (v ? v.replace(/^[\^~=v\s]+/, "") : null);

/** A Maven or npm purl's group and name: pkg:maven/org.x/y@1 → org.x, y. */
function fromPurl(purl: string | undefined): { group?: string; name?: string } {
  const m = /^pkg:[a-z]+\/(?:([^/@]+)\/)?([^/@?#]+)/.exec(purl ?? "");
  return m
    ? {
        ...(m[1] ? { group: decodeURIComponent(m[1]) } : {}),
        name: decodeURIComponent(m[2] as string),
      }
    : {};
}

function read(root: string, rel: string, skipped: Enrichment["skipped"]): unknown {
  try {
    return readProduct(root, rel, undefined, REPORT_BYTES);
  } catch (err) {
    if (!(err instanceof ProductError)) throw err;
    skipped.push({ path: `${RE_DIR}/${rel}`, reason: err.message.replace(/^refused: /, "") });
    return undefined;
  }
}

export function enrichLibraries(root: string, libs: Library[]): Enrichment {
  const skipped: Enrichment["skipped"] = [];
  const scan = scanStatus(root);
  const used = scan.status === "verified" || scan.status === "stale";
  const sbom = (used ? read(root, SBOM, skipped) : undefined) as
    { components?: unknown } | undefined;
  const vulns = (used ? read(root, VULNS, skipped) : undefined) as
    { matches?: unknown } | undefined;
  const components = Array.isArray(sbom?.components)
    ? sbom.components.slice(0, MAX_ITEMS)
    : undefined;
  const matches = Array.isArray(vulns?.matches) ? vulns.matches.slice(0, MAX_ITEMS) : undefined;

  const byKey = new Map<string, { version?: string; licences: string[] }[]>();
  for (const c of (components ?? []) as Record<string, unknown>[]) {
    const name = s(c?.["name"]);
    if (!name) continue;
    const licences: string[] = [];
    for (const l of (Array.isArray(c["licenses"]) ? c["licenses"].slice(0, 20) : []) as Record<
      string,
      unknown
    >[]) {
      const lic = l?.["license"] as Record<string, unknown> | undefined;
      const v = s(lic?.["id"]) ?? s(lic?.["name"]) ?? s(l?.["expression"]);
      if (v) licences.push(v);
    }
    const version = s(c["version"]);
    for (const k of keys(name, s(c["group"])))
      byKey.set(k, [
        ...(byKey.get(k) ?? []).slice(0, 7),
        { ...(version ? { version } : {}), licences },
      ]);
  }
  const cves = new Map<string, Map<string, { id: string; severity: string; version?: string }>>();
  for (const m of (matches ?? []) as Record<string, unknown>[]) {
    const v = m?.["vulnerability"] as Record<string, unknown> | undefined;
    const a = m?.["artifact"] as Record<string, unknown> | undefined;
    const id = s(v?.["id"]);
    const name = s(a?.["name"]);
    if (!id || !name) continue;
    const p = fromPurl(s(a?.["purl"]));
    const version = s(a?.["version"]);
    for (const k of keys(p.name ?? name, p.group)) {
      const list = cves.get(k) ?? new Map();
      if (list.size < 500)
        list.set(id, {
          id,
          severity: s(v?.["severity"]) ?? "Unknown",
          ...(version ? { version } : {}),
        });
      cves.set(k, list);
    }
  }

  const libraries = libs.map((lib): LibraryRow => {
    const want = bare(lib.version);
    const row: LibraryRow = { ...lib };
    if (components) {
      const found = (byKey.get(lib.name.toLowerCase()) ?? []).find(
        (c) => !want || c.version === want,
      );
      if (found) {
        row.licences = found.licences;
        if (found.version) row.resolvedVersion = found.version;
      }
    }
    if (matches) {
      const version = row.resolvedVersion ?? want;
      row.vulnerabilities = [...(cves.get(lib.name.toLowerCase())?.values() ?? [])]
        .filter((c) => !version || !c.version || c.version === version)
        .map((c) => ({ id: c.id, severity: c.severity }))
        .sort((x, y) => x.id.localeCompare(y.id));
    }
    return row;
  });
  const t = scan.provenance?.tools;
  const supplied = (rel: string): string | null =>
    scan.status === "unverified" && plainFile(root, `${RE_DIR}/${rel}`)
      ? `unverified, supplied file: ${RE_DIR}/${rel} (not used)`
      : null;
  return {
    libraries,
    licencesFrom: components && t ? `${RE_DIR}/${SBOM} (syft ${t.syft.version})` : supplied(SBOM),
    vulnerabilitiesFrom:
      matches && t
        ? `${RE_DIR}/${VULNS} (grype ${t.grype.version}, DB ${t.grype.dbBuilt})`
        : supplied(VULNS),
    scan: { status: scan.status, ...(scan.reason ? { reason: scan.reason } : {}) },
    skipped,
  };
}
