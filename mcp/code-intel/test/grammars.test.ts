// Grammar WASMs are pinned (npm versions in the lockfile; Kotlin, Swift and Dart vendored with SHA256SUMS and their
// licences) and each loads in web-tree-sitter.
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { GRAMMAR_SOURCES, LANGS, languageOf, parserFor } from "../src/grammars.js";

const GRAMMARS = resolve(import.meta.dirname, "../grammars");

describe("grammars", () => {
  it("every vendored file matches grammars/SHA256SUMS, and each WASM has its licence", () => {
    const lines = readFileSync(join(GRAMMARS, "SHA256SUMS"), "utf8").trim().split("\n");
    const files = lines.map((l) => l.split(/\s+/)[1]);
    expect(files).toEqual([
      "tree-sitter-dart.wasm",
      "tree-sitter-kotlin.wasm",
      "tree-sitter-swift.wasm",
      "LICENSE-dart",
      "LICENSE-kotlin",
      "LICENSE-swift",
    ]);
    for (const l of lines) {
      const [sum, file] = l.split(/\s+/);
      expect(
        createHash("sha256")
          .update(readFileSync(join(GRAMMARS, file ?? "")))
          .digest("hex"),
        file,
      ).toBe(sum);
    }
    for (const lang of ["dart", "kotlin", "swift"])
      expect(readFileSync(join(GRAMMARS, `LICENSE-${lang}`), "utf8")).toMatch(
        /Permission is hereby granted, free of charge/,
      );
  });

  it("each language's grammar loads and parses", async () => {
    expect(LANGS.sort()).toEqual([
      "csharp",
      "dart",
      "java",
      "javascript",
      "kotlin",
      "swift",
      "tsx",
      "typescript",
    ]);
    for (const lang of LANGS) {
      const tree = (await parserFor(lang)).parse("x");
      expect(tree?.rootNode.type, lang).toBeTruthy();
      tree?.delete();
      expect(GRAMMAR_SOURCES[lang]).toMatch(/MIT/);
    }
  });

  it("maps extensions to languages", () => {
    expect(languageOf("A.java")).toBe("java");
    expect(languageOf("build.gradle.kts")).toBe("kotlin");
    expect(languageOf("x/Y.CS")).toBe("csharp");
    expect(languageOf("a.mts")).toBe("typescript");
    expect(languageOf("a.tsx")).toBe("tsx");
    expect(languageOf("a.cjs")).toBe("javascript");
    expect(languageOf("a.swift")).toBe("swift");
    expect(languageOf("a.dart")).toBe("dart");
    expect(languageOf("a.py")).toBeUndefined();
    expect(languageOf("schema.sql")).toBeUndefined();
  });
});
