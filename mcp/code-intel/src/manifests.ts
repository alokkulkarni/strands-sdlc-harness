// Declared libraries from build manifests (REQ-RE-003, the library level): name, version and scope as written, each
// with the manifest line it comes from. Licences and CVEs need syft and grype or Snyk (dependency-analyst, E6).
import { basename } from "node:path";
import { lineIndex } from "./text.js";
import type { Span } from "./types.js";

export interface Library {
  ecosystem: string;
  name: string;
  version: string | null;
  scope: string;
  module: string;
  source: Span;
}

// Linear in the manifest (REQ-SEC-006): one line index per text, no ambiguous whitespace in the patterns, Maven
// blocks found with indexOf (an unclosed <dependency> ends the scan), npm names searched forward.

function npm(text: string, file: string, module: string): Library[] {
  let json: Record<string, unknown>;
  try {
    json = JSON.parse(text) as Record<string, unknown>;
  } catch {
    return [];
  }
  const out: Library[] = [];
  const lineAt = lineIndex(text);
  const scopes: [string, string][] = [
    ["dependencies", "runtime"],
    ["devDependencies", "dev"],
    ["peerDependencies", "peer"],
    ["optionalDependencies", "optional"],
  ];
  for (const [key, scope] of scopes) {
    const deps = json[key];
    if (!deps || typeof deps !== "object") continue;
    const block = text.indexOf(`"${key}"`);
    let pos = block; // keys appear in order: search forward from the previous one
    for (const [name, version] of Object.entries(deps as Record<string, unknown>)) {
      const at = text.indexOf(`"${name}"`, pos);
      if (at >= 0) pos = at + 1;
      const line = lineAt(at < 0 ? block : at);
      out.push({
        ecosystem: "npm",
        name,
        version: String(version),
        scope,
        module,
        source: { file, startLine: line, endLine: line },
      });
    }
  }
  return out;
}

function maven(text: string, file: string, module: string): Library[] {
  const out: Library[] = [];
  const lineAt = lineIndex(text);
  const OPEN = "<dependency>";
  const CLOSE = "</dependency>";
  for (let at = text.indexOf(OPEN); at >= 0;) {
    const close = text.indexOf(CLOSE, at + OPEN.length);
    if (close < 0) break; // unclosed: no later block can close either
    const body = text.slice(at + OPEN.length, close);
    const tag = (t: string): string | undefined =>
      new RegExp(`<${t}>([^<]*)</${t}>`).exec(body)?.[1]?.trim() || undefined;
    const group = tag("groupId");
    const artifact = tag("artifactId");
    if (group && artifact)
      out.push({
        ecosystem: "maven",
        name: `${group}:${artifact}`,
        version: tag("version") ?? null,
        scope: tag("scope") ?? "compile",
        module,
        source: { file, startLine: lineAt(at), endLine: lineAt(close + CLOSE.length) },
      });
    at = text.indexOf(OPEN, close + CLOSE.length);
  }
  return out;
}

function gradle(text: string, file: string, module: string): Library[] {
  const out: Library[] = [];
  const lineAt = lineIndex(text);
  const re =
    /\b(implementation|api|compileOnly|runtimeOnly|testImplementation|testRuntimeOnly|kapt|ksp|annotationProcessor)\s*(?:\(\s*)?["']([^"':\s]+):([^"':\s]+)(?::([^"'\s]+))?["']/g;
  for (const m of text.matchAll(re)) {
    const line = lineAt(m.index);
    out.push({
      ecosystem: "maven",
      name: `${m[2]}:${m[3]}`,
      version: m[4] ?? null,
      scope: m[1] as string,
      module,
      source: { file, startLine: line, endLine: line },
    });
  }
  return out;
}

function nuget(text: string, file: string, module: string): Library[] {
  const out: Library[] = [];
  const lineAt = lineIndex(text);
  for (const m of text.matchAll(
    /<PackageReference\s+Include="([^"]+)"(?:\s+Version="([^"]+)")?/g,
  )) {
    const line = lineAt(m.index);
    out.push({
      ecosystem: "nuget",
      name: m[1] as string,
      version: m[2] ?? null,
      scope: "runtime",
      module,
      source: { file, startLine: line, endLine: line },
    });
  }
  return out;
}

function pub(text: string, file: string, module: string): Library[] {
  const out: Library[] = [];
  const lines = text.split("\n");
  let scope: string | undefined;
  lines.forEach((l, i) => {
    const section = /^(dependencies|dev_dependencies|dependency_overrides):\s*$/.exec(l);
    if (section)
      scope =
        section[1] === "dependencies"
          ? "runtime"
          : section[1] === "dev_dependencies"
            ? "dev"
            : "override";
    else if (/^\S/.test(l)) scope = undefined;
    else if (scope) {
      const m = /^ {2}([\w-]+):\s*(.*)$/.exec(l);
      if (m) {
        const version = (m[2] as string).trim().replace(/^["']|["']$/g, "");
        out.push({
          ecosystem: "pub",
          name: m[1] as string,
          version: version || null,
          scope,
          module,
          source: { file, startLine: i + 1, endLine: i + 1 },
        });
      }
    }
  });
  return out;
}

function swiftpm(text: string, file: string, module: string): Library[] {
  const out: Library[] = [];
  const lineAt = lineIndex(text);
  for (const m of text.matchAll(
    /\.package\(\s*url:\s*"([^"]+)"\s*,\s*(?:(?:from:|exact:|\.upToNextMajor\(from:|\.upToNextMinor\(from:)\s*)?"?([^"),]+)"?/g,
  )) {
    const line = lineAt(m.index);
    const name = (m[1] as string)
      .replace(/\.git$/, "")
      .split("/")
      .pop() as string;
    out.push({
      ecosystem: "swiftpm",
      name,
      version: (m[2] as string).trim(),
      scope: "runtime",
      module,
      source: { file, startLine: line, endLine: line },
    });
  }
  return out;
}

function gomod(text: string, file: string, module: string): Library[] {
  const out: Library[] = [];
  const lineAt = lineIndex(text);
  for (const m of text.matchAll(
    /^[ \t]*(?:require[ \t]+)?([a-z0-9.-]+\.[a-z]{2,}\/\S+)[ \t]+(v\S+)/gm,
  )) {
    const line = lineAt(m.index + (m[0].length - m[0].trimStart().length));
    out.push({
      ecosystem: "go",
      name: m[1] as string,
      version: m[2] as string,
      scope: "runtime",
      module,
      source: { file, startLine: line, endLine: line },
    });
  }
  return out;
}

/** Libraries a manifest declares (unknown manifests declare none). */
export function libraries(file: string, text: string, module: string): Library[] {
  const name = basename(file);
  if (name === "package.json") return npm(text, file, module);
  if (name === "pom.xml") return maven(text, file, module);
  if (name === "build.gradle" || name === "build.gradle.kts") return gradle(text, file, module);
  if (/\.(cs|fs|vb)proj$/.test(name)) return nuget(text, file, module);
  if (name === "pubspec.yaml") return pub(text, file, module);
  if (name === "Package.swift") return swiftpm(text, file, module);
  if (name === "go.mod") return gomod(text, file, module);
  return [];
}
