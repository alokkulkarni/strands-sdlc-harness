import { extname } from "node:path";
import type { Parser } from "web-tree-sitter";
import { languageOf, parserFor } from "../grammars.js";
import type { Lang } from "../types.js";
import type { FileFacts } from "./facts.js";
import { csharp } from "./langs/csharp.js";
import { dart } from "./langs/dart.js";
import { java } from "./langs/java.js";
import { kotlin } from "./langs/kotlin.js";
import { swift } from "./langs/swift.js";
import { javascript, tsx, typescript } from "./langs/typescript.js";
import type { Spec } from "./spec.js";
import { FEATURE, featureFacts, STYLESHEET, styleFacts } from "./assets.js";
import { plainFacts, sqlFacts, walkTree } from "./walker.js";

export type { FileFacts, Ref } from "./facts.js";

const SPECS: Record<Lang, Spec> = {
  java,
  kotlin,
  csharp,
  typescript,
  tsx,
  javascript,
  swift,
  dart,
};
const parsers = new Map<Lang, Parser>();

/** The facts of one file: parsed when a grammar covers it, scanned for SQL when it is .sql, else just its File node. */
export async function extractFile(file: string, text: string): Promise<FileFacts> {
  if (extname(file).toLowerCase() === ".sql") return sqlFacts(file, text);
  if (STYLESHEET.test(file)) return styleFacts(file, text);
  if (FEATURE.test(file)) return featureFacts(file, text);
  const lang = languageOf(file);
  if (!lang) return plainFacts(file, text);
  let parser = parsers.get(lang);
  if (!parser) {
    parser = await parserFor(lang);
    parsers.set(lang, parser);
  }
  const tree = parser.parse(text);
  /* c8 ignore next */
  if (!tree) return plainFacts(file, text);
  try {
    return walkTree(tree, SPECS[lang], file, text);
  } finally {
    tree.delete();
  }
}
