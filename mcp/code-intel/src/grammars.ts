// Tree-sitter grammars as WASM (web-tree-sitter): Java, C#, TypeScript, TSX and JavaScript from
// @vscode/tree-sitter-wasm; Kotlin, Swift and Dart built from their npm releases into grammars/ (scripts/build-grammars.mjs).
import { createRequire } from "node:module";
import { dirname, extname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { Language, Parser } from "web-tree-sitter";
import type { Lang } from "./types.js";

const require = createRequire(import.meta.url);
/** The package root: src/ (tests) and dist/ (built) are both one level below it. */
const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");

const VSCODE = join(dirname(require.resolve("@vscode/tree-sitter-wasm/package.json")), "wasm");
const WASM: Record<Lang, string> = {
  java: join(VSCODE, "tree-sitter-java.wasm"),
  csharp: join(VSCODE, "tree-sitter-c-sharp.wasm"),
  typescript: join(VSCODE, "tree-sitter-typescript.wasm"),
  tsx: join(VSCODE, "tree-sitter-tsx.wasm"),
  javascript: join(VSCODE, "tree-sitter-javascript.wasm"),
  kotlin: join(ROOT, "grammars/tree-sitter-kotlin.wasm"),
  swift: join(ROOT, "grammars/tree-sitter-swift.wasm"),
  dart: join(ROOT, "grammars/tree-sitter-dart.wasm"),
};

export const LANGS = Object.keys(WASM) as Lang[];

const EXTENSIONS: Record<string, Lang> = {
  ".java": "java",
  ".kt": "kotlin",
  ".kts": "kotlin",
  ".cs": "csharp",
  ".ts": "typescript",
  ".mts": "typescript",
  ".cts": "typescript",
  ".tsx": "tsx",
  ".js": "javascript",
  ".jsx": "javascript",
  ".mjs": "javascript",
  ".cjs": "javascript",
  ".swift": "swift",
  ".dart": "dart",
};

/** The parsed language of a path, by extension (undefined: not parsed). */
export function languageOf(path: string): Lang | undefined {
  return EXTENSIONS[extname(path).toLowerCase()];
}

let ready: Promise<void> | undefined;
const loaded = new Map<Lang, Language>();

/** A parser for the language (web-tree-sitter initialised once; each grammar loaded once). */
export async function parserFor(lang: Lang): Promise<Parser> {
  ready ??= Parser.init({
    locateFile: () => require.resolve("web-tree-sitter/web-tree-sitter.wasm"),
  });
  await ready;
  let language = loaded.get(lang);
  if (!language) {
    language = await Language.load(WASM[lang]);
    loaded.set(lang, language);
  }
  const parser = new Parser();
  parser.setLanguage(language);
  return parser;
}

/** Where each grammar comes from, for inventory.json and the spike (pinned versions, licences). */
export const GRAMMAR_SOURCES: Record<Lang, string> = {
  java: "@vscode/tree-sitter-wasm@0.3.1 (tree-sitter-java 0.23.5, MIT)",
  csharp: "@vscode/tree-sitter-wasm@0.3.1 (tree-sitter-c-sharp, MIT)",
  typescript: "@vscode/tree-sitter-wasm@0.3.1 (tree-sitter-typescript 0.23.2, MIT)",
  tsx: "@vscode/tree-sitter-wasm@0.3.1 (tree-sitter-typescript 0.23.2, MIT)",
  javascript: "@vscode/tree-sitter-wasm@0.3.1 (tree-sitter-javascript 0.25.0, MIT)",
  kotlin: "grammars/ (@tree-sitter-grammars/tree-sitter-kotlin 1.1.0, MIT)",
  swift: "grammars/ (tree-sitter-swift 0.7.1, MIT)",
  dart: "grammars/ (tree-sitter-dart 1.0.0, MIT)",
};
