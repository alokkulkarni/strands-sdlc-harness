// The inventory's delivery section (D-57, owner decision 148; REQ-RE-001; SDD 05 §2): every Dockerfile with the module
// whose directory holds it, its base images (FROM), exposed ports and health check; every Compose file with its
// services (build context and so the Dockerfile and module, or image; ports, depends_on, health check, profiles);
// every GitHub Actions workflow with its triggers, jobs, the actions they use and the commands their run steps start;
// the harness's own workflows and another CI system's file by path only. Each entry cites file:line. The files are
// the core's delivery finder's (shared with `harness plan extend` and `harness delivery verify`), so node_modules/ and
// vendor/ are skipped; a file that cannot be read is listed in `skipped` with the reason, and what cannot be parsed in
// the file's `problems`, never dropped. `.dockerignore` files are not listed (SDD 05 §2 names none).
import { composeBuilds, findDelivery, isRootCompose, readYaml } from "@sdlc-harness/core";
import { isMap, isScalar, LineCounter, type Document, type Node, type Pair } from "yaml";
import type { Span } from "./types.js";

export interface DockerfileEntry {
  path: string;
  /** The module whose directory holds it (what it builds). */
  module: string;
  /** Each stage's base: an image, or an earlier stage (`stage: true`); `as` the stage's own name. */
  from: { image: string; as?: string; stage?: true; source: Span }[];
  expose: { port: string; source: Span }[];
  /** The last HEALTHCHECK instruction (NONE turns the base image's off); absent when the file declares none. */
  healthcheck?: { none: boolean; source: Span };
  /** what could not be read as Docker reads it (an unterminated heredoc), when anything */
  problems?: string[];
  source: Span;
}

export interface ComposeService {
  name: string;
  build?: { context: string; dockerfile: string; module: string };
  image?: string;
  ports: string[];
  dependsOn: string[];
  /** a `healthcheck` that is not `disable: true` */
  healthcheck: boolean;
  profiles: string[];
  source: Span;
}

export interface ComposeEntry {
  path: string;
  /** the root Compose file (`compose.yaml` and its three other names at the repository root) */
  root: boolean;
  /** an overlay: `compose.<name>.yaml` (or `docker-compose.<name>.yml` and the other names), anywhere */
  overlay: boolean;
  services: ComposeService[];
  problems: string[];
  source: Span;
}

export interface WorkflowEntry {
  path: string;
  triggers: string[];
  jobs: { id: string; uses: string[]; runs: string[]; source: Span }[];
  problems: string[];
  source: Span;
}

export interface Delivery {
  dockerfiles: DockerfileEntry[];
  compose: ComposeEntry[];
  workflows: WorkflowEntry[];
  /** the harness's own workflows, by path only */
  harnessWorkflows: string[];
  /** another CI system's file, by path only */
  otherCi: string[];
  /** delivery files that could not be read, with the reason */
  skipped: { path: string; reason: string }[];
}

/** A file's text, or why it cannot be read (a symlink, too large, binary, missing). */
export type ReadResult = { text: string } | { reason: string };

const lineCount = (text: string): number =>
  text === "" ? 1 : text.split("\n").length - (text.endsWith("\n") ? 1 : 0);

/**
 * The delivery section of the files among `paths`: `read` gives a file's text, `moduleOf` the module id of a path.
 * Linear in the files' total size.
 */
export function deliverySection(
  paths: Iterable<string>,
  read: (path: string) => ReadResult,
  moduleOf: (path: string) => string,
): Delivery {
  const out: Delivery = {
    dockerfiles: [],
    compose: [],
    workflows: [],
    harnessWorkflows: [],
    otherCi: [],
    skipped: [],
  };
  for (const { path, kind } of findDelivery(paths)) {
    if (kind === "harness-workflow") {
      out.harnessWorkflows.push(path);
      continue;
    }
    if (kind === "other-ci") {
      out.otherCi.push(path);
      continue;
    }
    if (kind === "dockerignore") continue;
    const r = read(path);
    if ("reason" in r) {
      out.skipped.push({ path, reason: r.reason });
      continue;
    }
    if (kind === "dockerfile") out.dockerfiles.push(dockerfile(path, r.text, moduleOf));
    else if (kind === "compose") out.compose.push(compose(path, r.text, moduleOf));
    else out.workflows.push(workflow(path, r.text));
  }
  return out;
}

const INSTRUCTION = /^\s*([A-Za-z]+)(?:\s+([\s\S]*))?$/;
/** A heredoc's start in an instruction (`<<EOF`, `<<-EOF`, `<<"EOF"`): its body lines are no instructions. */
const HEREDOC = /(?<![<\S])<<(-?)(["']?)([A-Za-z_][A-Za-z0-9_]*)\2/g;
/** The instructions BuildKit reads heredocs in. */
const HEREDOC_IN = /^\s*(?:RUN|COPY|ADD)\s/i;
const SKIPPED = /^\s*(?:#|$)/;

/**
 * One Dockerfile, read as Docker reads it: an instruction's continued lines (after the escape character) joined,
 * comment and blank lines inside one skipped, and BuildKit heredoc bodies skipped up to their terminator.
 */
function dockerfile(
  path: string,
  text: string,
  moduleOf: (path: string) => string,
): DockerfileEntry {
  const lines = text.split("\n").map((l) => l.replace(/\r$/, ""));
  // a parser directive at the top may change the escape character to a backtick
  let escape = "\\";
  for (const l of lines) {
    const m = /^#\s*escape\s*=\s*(\S)\s*$/i.exec(l);
    if (m) {
      escape = m[1] as string;
      break;
    }
    if (!/^#\s*\w+\s*=/.test(l)) break;
  }
  const entry: DockerfileEntry = {
    path,
    module: moduleOf(path),
    from: [],
    expose: [],
    source: { file: path, startLine: 1, endLine: lineCount(text) },
  };
  const stages = new Set<string>();
  const instruction = (joined: string, at: Span): void => {
    const m = INSTRUCTION.exec(joined);
    if (!m) return;
    const keyword = (m[1] as string).toUpperCase();
    const args = (m[2] ?? "").trim();
    if (keyword === "FROM") {
      const words = args.split(/\s+/).filter((w) => !w.startsWith("--"));
      const image = words[0] ?? "";
      const as = words[1]?.toLowerCase() === "as" ? words[2] : undefined;
      entry.from.push({
        image,
        ...(as ? { as } : {}),
        ...(stages.has(image.toLowerCase()) ? { stage: true as const } : {}),
        source: at,
      });
      if (as) stages.add(as.toLowerCase());
    } else if (keyword === "EXPOSE") {
      for (const port of args.split(/\s+/).filter(Boolean)) entry.expose.push({ port, source: at });
    } else if (keyword === "HEALTHCHECK") {
      entry.healthcheck = { none: /^none$/i.test(args), source: at };
    }
  };
  let unterminated = false;
  let i = 0;
  while (i < lines.length) {
    if (SKIPPED.test(lines[i] as string)) {
      i++;
      continue;
    }
    // one instruction: its lines joined while each ends with the escape character
    const startLine = i + 1;
    let endLine = startLine;
    const parts: string[] = [];
    for (;;) {
      const t = (lines[i] as string).trimEnd();
      endLine = i + 1;
      i++;
      if (!t.endsWith(escape)) {
        parts.push(t);
        break;
      }
      parts.push(t.slice(0, -escape.length));
      // comment and blank lines inside a continued instruction are dropped
      while (i < lines.length && SKIPPED.test(lines[i] as string)) i++;
      if (i >= lines.length) break;
    }
    const joined = parts.join(" ");
    instruction(joined, { file: path, startLine, endLine });
    // heredoc bodies of RUN, COPY and ADD, each up to its terminator (`<<-` allows leading tabs); one with no
    // terminator is named and its lines read on as instructions, never dropped
    // (after one with no terminator, none is looked for again: each search would read to the end of the file)
    if (!unterminated && HEREDOC_IN.test(joined))
      for (const h of joined.matchAll(HEREDOC)) {
        const word = h[3] as string;
        const tabs = h[1] === "-";
        let j = i;
        while (
          j < lines.length &&
          (tabs ? (lines[j] as string).replace(/^\t+/, "") : lines[j]) !== word
        )
          j++;
        if (j >= lines.length) {
          (entry.problems ??= []).push(
            `${path}:${startLine}: the heredoc ${word} has no terminator line`,
          );
          unterminated = true;
          break;
        }
        i = j + 1;
      }
  }
  return entry;
}

/** The repository-relative span of a YAML pair, from its key to the end of its value. */
function pairSpan(file: string, lc: LineCounter, text: string, pair: Pair): Span {
  const key = pair.key as Node | null;
  const value = pair.value as Node | null;
  const start = key?.range?.[0] ?? 0;
  const end = Math.max(start, (value?.range?.[1] ?? key?.range?.[1] ?? start) - 1);
  // the value's end may sit after its trailing newline: cite the last character that is not one
  let e = end;
  while (e > start && (text[e] === "\n" || text[e] === "\r" || text[e] === " ")) e--;
  return { file, startLine: lc.linePos(start).line, endLine: lc.linePos(e).line };
}

function yamlDoc(
  path: string,
  text: string,
): { doc?: Document; lc: LineCounter; problem?: string } {
  const lc = new LineCounter();
  const { doc, error } = readYaml(text, lc);
  return error === undefined
    ? { doc, lc }
    : { lc, problem: `${path} is not valid YAML (${error})` };
}

const isObject = (v: unknown): v is Record<string, unknown> =>
  typeof v === "object" && v !== null && !Array.isArray(v);

/** The document as plain data, converted once (aliases and merge keys resolved), or undefined with the problem. */
function plain(
  path: string,
  doc: Document,
  problems: string[],
): Record<string, unknown> | undefined {
  try {
    const js: unknown = doc.toJS();
    return isObject(js) ? js : undefined;
  } catch (err) {
    problems.push(`${path} cannot be read (${(err as Error).message.split("\n")[0]})`);
    return undefined;
  }
}

const strings = (v: unknown): string[] =>
  Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : [];

/** A Compose port, short (`"8080:8080"`, `8080`) or long (`{ target, published }`), as one string. */
function port(p: unknown): string | undefined {
  if (typeof p === "string" || typeof p === "number") return String(p);
  if (p && typeof p === "object" && !Array.isArray(p)) {
    const o = p as Record<string, unknown>;
    if (o["target"] === undefined) return undefined;
    const target = String(o["target"]);
    return o["published"] !== undefined ? `${String(o["published"])}:${target}` : target;
  }
  return undefined;
}

const OVERLAY = /^(?:docker-)?compose\.[^/]+\.ya?ml$/;

function compose(path: string, text: string, moduleOf: (path: string) => string): ComposeEntry {
  const entry: ComposeEntry = {
    path,
    root: isRootCompose(path),
    overlay: OVERLAY.test(path.slice(path.lastIndexOf("/") + 1)),
    services: [],
    problems: [],
    source: { file: path, startLine: 1, endLine: lineCount(text) },
  };
  const { doc, lc, problem } = yamlDoc(path, text);
  if (!doc) {
    entry.problems.push(problem as string);
    return entry;
  }
  // the build contexts and Dockerfiles, resolved as plan extend resolves them (and their problems)
  const { builds, problems } = composeBuilds(text, path);
  entry.problems.push(...problems);
  const byService = new Map(builds.map((b) => [b.service, b]));
  const js = plain(path, doc, entry.problems)?.["services"];
  if (!isObject(js)) return entry;
  // the services as Compose reads them (merged and aliased in too), each cited at its own key when it has one
  const spans = keySpans(
    path,
    lc,
    text,
    isMap(doc.contents) ? doc.contents.get("services", true) : undefined,
  );
  for (const name of Object.keys(js)) {
    const def = js[name];
    if (!isObject(def)) continue; // named in problems by composeBuilds
    const b = byService.get(name);
    const deps = def["depends_on"];
    const hc = def["healthcheck"];
    const ports: string[] = [];
    if (Array.isArray(def["ports"]))
      for (const p of def["ports"]) {
        const s = port(p);
        if (s !== undefined) ports.push(s);
      }
    entry.services.push({
      name,
      ...(b
        ? {
            build: {
              context: b.context,
              dockerfile: b.dockerfile,
              module: moduleOf(b.context === "." ? "Dockerfile" : `${b.context}/Dockerfile`),
            },
          }
        : {}),
      ...(typeof def["image"] === "string" ? { image: def["image"] } : {}),
      ports,
      dependsOn: Array.isArray(deps)
        ? strings(deps)
        : deps && typeof deps === "object"
          ? Object.keys(deps)
          : [],
      healthcheck: healthy(hc),
      profiles: strings(def["profiles"]),
      source: spans.get(name) ?? entry.source,
    });
  }
  return entry;
}

/** Each plain key's span in a mapping node (a merge key or an alias has none: the caller cites the file). */
function keySpans(file: string, lc: LineCounter, text: string, node: unknown): Map<string, Span> {
  const out = new Map<string, Span>();
  if (!isMap(node)) return out;
  for (const pair of node.items) {
    if (!isScalar(pair.key)) continue;
    const key = String(pair.key.value);
    if (key !== "<<") out.set(key, pairSpan(file, lc, text, pair));
  }
  return out;
}

/** A Compose `healthcheck` that is on: neither `disable: true` nor a `test` of `NONE`. */
function healthy(hc: unknown): boolean {
  if (!hc || typeof hc !== "object" || Array.isArray(hc)) return false;
  const h = hc as Record<string, unknown>;
  if (h["disable"] === true) return false;
  const test = h["test"];
  return !(test === "NONE" || (Array.isArray(test) && test[0] === "NONE"));
}

/** A workflow's triggers: `on` as a string, a list or a mapping's keys. */
function triggers(on: unknown): string[] {
  if (typeof on === "string") return [on];
  if (Array.isArray(on)) return strings(on);
  if (on && typeof on === "object") return Object.keys(on);
  return [];
}

function workflow(path: string, text: string): WorkflowEntry {
  const entry: WorkflowEntry = {
    path,
    triggers: [],
    jobs: [],
    problems: [],
    source: { file: path, startLine: 1, endLine: lineCount(text) },
  };
  const { doc, lc, problem } = yamlDoc(path, text);
  if (!doc) {
    entry.problems.push(problem as string);
    return entry;
  }
  const top = doc.contents;
  if (!isMap(top)) {
    entry.problems.push(`${path} has no jobs mapping`);
    return entry;
  }
  const js = plain(path, doc, entry.problems);
  if (!js) return entry;
  entry.triggers = triggers(js["on"]);
  const jobsJs = js["jobs"];
  if (!isObject(jobsJs)) {
    entry.problems.push(`${path} has no jobs mapping`);
    return entry;
  }
  const spans = keySpans(path, lc, text, top.get("jobs", true));
  for (const id of Object.keys(jobsJs)) {
    const job = jobsJs[id];
    if (!isObject(job)) {
      entry.problems.push(`${path}: job ${id} is not a mapping`);
      continue;
    }
    const uses: string[] = typeof job["uses"] === "string" ? [job["uses"]] : [];
    const runs: string[] = [];
    if (job["steps"] !== undefined && !Array.isArray(job["steps"])) {
      entry.problems.push(`${path}: job ${id}'s steps are not a list`);
    } else if (Array.isArray(job["steps"])) {
      for (const step of job["steps"] as unknown[]) {
        if (!step || typeof step !== "object") continue;
        const s = step as Record<string, unknown>;
        if (typeof s["uses"] === "string") uses.push(s["uses"]);
        if (typeof s["run"] === "string")
          for (const l of s["run"].split("\n")) {
            const t = l.trim();
            if (t !== "" && !t.startsWith("#")) runs.push(t);
          }
      }
    }
    entry.jobs.push({ id, uses, runs, source: spans.get(id) ?? entry.source });
  }
  return entry;
}
