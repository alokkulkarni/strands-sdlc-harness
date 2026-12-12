// The five sdlc-harness core helpers code-intel imports (D-43), vendored so it builds alone: readYaml, composeBuilds,
// findDelivery and isRootCompose from packages/core/src/delivery.ts, and validateSchema from schemas.ts with the
// issues.ts it returns, at 21adf8c. Verbatim below their imports, except that SCHEMA_NAMES keeps only the one schema
// code-intel validates (rule-register, vendored in ../schemas/). The Python port of delivery.ts comes in M10.
import { readFileSync } from "node:fs";
import { posix } from "node:path";
import { fileURLToPath } from "node:url";
import ajvModule, { type ErrorObject, type ValidateFunction } from "ajv/dist/2020.js";
import formatsModule from "ajv-formats";
import YAML, { isScalar, visit, type Document, type LineCounter } from "yaml";

// ---- packages/core/src/issues.ts ----

/** One validation finding. `rule` names the check (e.g. "schema", "cycle", "destructive-grant"). */
export interface Issue {
  rule: string;
  path: string;
  message: string;
}

export interface Result {
  ok: boolean;
  issues: Issue[];
}

export const result = (issues: Issue[]): Result => ({ ok: issues.length === 0, issues });

export const issue = (rule: string, path: string, message: string): Issue => ({
  rule,
  path,
  message,
});

// ---- packages/core/src/schemas.ts ----

// ajv and ajv-formats are CommonJS with a default export; under NodeNext the default import is the module.
const Ajv2020 = ajvModule as unknown as typeof ajvModule.default;
const addFormats = formatsModule as unknown as typeof formatsModule.default;

export const SCHEMA_NAMES = ["rule-register"] as const;

export type SchemaName = (typeof SCHEMA_NAMES)[number];

/** Directory holding the JSON Schemas (packages/core/schemas), from src/ or dist/ alike. */
export const SCHEMA_DIR = fileURLToPath(new URL("../schemas/", import.meta.url));

let validators: Map<string, ValidateFunction> | undefined;

function compileAll(): Map<string, ValidateFunction> {
  const ajv = new Ajv2020({
    strict: true,
    strictTypes: true,
    strictRequired: true,
    allErrors: true,
  });
  addFormats(ajv);
  // Add every schema before compiling: they $ref each other by absolute $id.
  for (const name of SCHEMA_NAMES) {
    ajv.addSchema(JSON.parse(readFileSync(`${SCHEMA_DIR}${name}.schema.json`, "utf8")), name);
  }
  return new Map(SCHEMA_NAMES.map((name) => [name, ajv.getSchema(name) as ValidateFunction]));
}

function toIssue(e: ErrorObject): Issue {
  const detail = Object.entries(e.params)
    .map(([k, v]) => `${k}=${JSON.stringify(v)}`)
    .join(", ");
  return issue(
    "schema",
    e.instancePath || "/",
    `${e.message ?? e.keyword}${detail ? ` (${detail})` : ""}`,
  );
}

/** Validates data against one of the harness JSON Schemas (Ajv 2020, strict mode). */
export function validateSchema(name: SchemaName, data: unknown): Result {
  validators ??= compileAll();
  const validate = validators.get(name);
  if (!validate) throw new Error(`unknown schema: ${name}`);
  return validate(data) ? result([]) : result((validate.errors ?? []).map(toIssue));
}

// ---- packages/core/src/delivery.ts ----

/**
 * The delivery finder (SDD 05 §2, SDD 02 §3; REQ-RE-001, REQ-ORC-015): which of a repository's paths are delivery
 * files — Dockerfiles and their `.dockerignore`s, Compose files, GitHub Actions workflows (the product's and the
 * harness's own) and another CI system's file — and which Dockerfile each Compose service builds from which context.
 * Pure over the paths and texts it is given: `harness plan extend` feeds it a committed tree (the delivery node's
 * outputs), the brownfield inventory its file list.
 */

/** A delivery file's kind. `harness-workflow` and `other-ci` are listed by path only and are no node's to change. */
export type DeliveryKind =
  "dockerfile" | "dockerignore" | "compose" | "workflow" | "harness-workflow" | "other-ci";

export interface DeliveryFile {
  path: string;
  kind: DeliveryKind;
}

/** A Compose service's build: its context and Dockerfile, relative to the repository root (`.` the root). */
export interface ComposeBuild {
  service: string;
  context: string;
  dockerfile: string;
}

const COMPOSE = /^(?:docker-)?compose(?:\.[^/]+)?\.ya?ml$/;
const ROOT_COMPOSE = /^(?:docker-)?compose\.ya?ml$/;
const WORKFLOW = /^\.github\/workflows\/[^/]+\.ya?ml$/;
const HARNESS_WORKFLOW = /^\.github\/workflows\/(?:harness-[^/]*|copilot-setup-steps)\.yml$/;
/** Another CI system's file, at the repository root (listed by path only, never parsed). */
const OTHER_CI = new Set([
  ".gitlab-ci.yml",
  "Jenkinsfile",
  ".circleci/config.yml",
  "azure-pipelines.yml",
]);
/** Directories the finder skips (a rule of its own): installed and vendored dependencies, and the harness's state. */
const SKIP = new Set(["node_modules", "vendor", ".harness", ".git"]);

/** The delivery kind of a repository-relative path, or undefined when it is none. */
export function deliveryKind(path: string): DeliveryKind | undefined {
  const name = path.slice(path.lastIndexOf("/") + 1);
  if (name === ".dockerignore" || name.endsWith(".dockerignore")) return "dockerignore";
  if (
    name === "Dockerfile" ||
    name === "Containerfile" ||
    name.startsWith("Dockerfile.") ||
    name.endsWith(".Dockerfile")
  )
    return "dockerfile";
  if (HARNESS_WORKFLOW.test(path)) return "harness-workflow";
  if (WORKFLOW.test(path)) return "workflow";
  if (OTHER_CI.has(path)) return "other-ci";
  if (COMPOSE.test(name)) return "compose";
  return undefined;
}

/** A Compose file at the repository root that is no overlay (`compose.yaml` and its three other names). */
export const isRootCompose = (path: string): boolean => ROOT_COMPOSE.test(path);

/**
 * The delivery files among `paths` (repository-relative, `/`-separated), sorted by path and each once; paths under
 * `node_modules/`, `vendor/`, `.harness/` or `.git/` are skipped. Linear in the paths' total length (and the sort).
 */
export function findDelivery(paths: Iterable<string>): DeliveryFile[] {
  const found = new Map<string, DeliveryKind>();
  for (const path of paths) {
    if (found.has(path) || path.split("/").some((s) => SKIP.has(s))) continue;
    const kind = deliveryKind(path);
    if (kind) found.set(path, kind);
  }
  return [...found.keys()]
    .sort((a, b) => (a < b ? -1 : a > b ? 1 : 0))
    .map((path) => ({ path, kind: found.get(path) as DeliveryKind }));
}

const REMOTE = /^(?:[A-Za-z][A-Za-z0-9+.-]*:\/\/|git@|github\.com\/)/;

/** A path joined and normalised inside the repository, or undefined when it leaves it or is absolute. */
function inside(from: string, path: string): string | undefined {
  if (path.startsWith("/") || path.includes("\\")) return undefined;
  const p = posix.normalize(posix.join(from, path)).replace(/\/+$/, "");
  if (p === ".." || p.startsWith("../")) return undefined;
  return p === "" ? "." : p;
}

/**
 * A YAML document read in time linear in its size: merge keys on, and duplicate keys found in one pass with a set per
 * mapping (the yaml library's own check compares each key with every earlier one). `error` is the first parse error or
 * duplicate key, as one line; the caller treats either as a file that is not valid YAML.
 */
export function readYaml(
  text: string,
  lineCounter?: LineCounter,
): { doc: Document; error?: string } {
  const doc = YAML.parseDocument(text, {
    merge: true,
    uniqueKeys: false,
    ...(lineCounter ? { lineCounter } : {}),
  });
  const first = doc.errors[0];
  if (first) return { doc, error: first.message.split("\n")[0] as string };
  let dup: string | undefined;
  visit(doc, {
    Map(_, map) {
      const seen = new Set<string>();
      for (const pair of map.items) {
        const key = isScalar(pair.key) ? String(pair.key.value) : String(pair.key);
        if (seen.has(key)) {
          dup = key;
          return visit.BREAK;
        }
        seen.add(key);
      }
      return undefined;
    },
  });
  return dup === undefined
    ? { doc }
    : { doc, error: `Map keys must be unique (${JSON.stringify(dup)})` };
}

/**
 * The builds of one Compose file (`file` its repository-relative path): each service's build context and Dockerfile,
 * resolved from the file's own directory. A remote context and an inline Dockerfile build nothing found here and are
 * left out; a file that is not valid YAML or has a `services` that is not a mapping, and a service that is not a
 * mapping, has a `build` that is neither a path nor a mapping or a context or Dockerfile outside the repository, is
 * named in `problems` (so the caller can count what it leaves out), never guessed.
 */
export function composeBuilds(
  text: string,
  file: string,
): { builds: ComposeBuild[]; problems: string[] } {
  const read = readYaml(text);
  if (read.error !== undefined)
    return { builds: [], problems: [`${file} is not valid YAML (${read.error})`] };
  let doc: unknown;
  try {
    doc = read.doc.toJS();
  } catch (err) {
    return {
      builds: [],
      problems: [`${file} is not valid YAML (${(err as Error).message.split("\n")[0]})`],
    };
  }
  const isMap = (v: unknown): v is Record<string, unknown> =>
    typeof v === "object" && v !== null && !Array.isArray(v);
  if (!isMap(doc)) return { builds: [], problems: [`${file} has no services mapping`] };
  const services = doc["services"];
  if (services === undefined || services === null) return { builds: [], problems: [] };
  if (!isMap(services)) return { builds: [], problems: [`${file} has no services mapping`] };
  const dir = posix.dirname(file);
  const builds: ComposeBuild[] = [];
  const problems: string[] = [];
  for (const [service, def] of Object.entries(services)) {
    if (!isMap(def)) {
      problems.push(`${file}: service ${service} is not a mapping`);
      continue;
    }
    const build = def["build"];
    if (build === undefined) continue;
    let context: unknown = ".";
    let dockerfile: unknown = "Dockerfile";
    if (typeof build === "string") context = build;
    else if (isMap(build)) {
      if (build["dockerfile_inline"] !== undefined) continue;
      context = build["context"] ?? ".";
      dockerfile = build["dockerfile"] ?? "Dockerfile";
    } else {
      problems.push(`${file}: service ${service}'s build is neither a path nor a mapping`);
      continue;
    }
    if (typeof context !== "string" || typeof dockerfile !== "string") {
      problems.push(`${file}: service ${service}'s build context or Dockerfile is not a path`);
      continue;
    }
    // a remote context builds nothing found in this repository
    if (REMOTE.test(context)) continue;
    const ctx = inside(dir, context);
    if (ctx === undefined) {
      problems.push(`${file}: service ${service}'s context ${context} is outside the repository`);
      continue;
    }
    const df = inside(ctx, dockerfile);
    if (df === undefined) {
      problems.push(
        `${file}: service ${service}'s Dockerfile ${dockerfile} is outside the repository`,
      );
      continue;
    }
    builds.push({ service, context: ctx, dockerfile: df });
  }
  return { builds, problems };
}
