// What a language contributes to the generic walker (walker.ts): which syntax nodes declare symbols, call, import,
// carry strings, comments and decisions. Everything else (ids, spans, SQL, HTTP, endpoints, findings) is shared.
import type { Node } from "web-tree-sitter";
import type { Lang, SymbolKind } from "../types.js";
import { MAX_RECEIVER } from "../text.js";
import { stringValue } from "./strings.js";

/** An annotation or attribute: `@GetMapping("/{id}")`, `[HttpGet("{id}")]`. */
export interface Annotation {
  name: string;
  /** Positional string arguments, in order. */
  args: string[];
  /** Named arguments: `value = "/x"`, `method = RequestMethod.POST` (as written). */
  pairs: Record<string, string>;
  line: number;
  /** Every argument value by key ("" for positional ones), arrays flattened (Java, Kotlin): what messaging and ORM
   * names are read from, a literal or a constant's name, never guessed. */
  values?: Record<string, AnnValue[]>;
}

/** An annotation argument: a string literal, a constant's (possibly qualified) name, or another expression. */
export type AnnValue = { s: string } | { ref: string } | { expr: true };

export interface SymbolDecl {
  subkind: SymbolKind;
  name: string;
  /** The last node of the declaration when its body is a later sibling (Dart). */
  end?: Node;
}

export interface CallSite {
  name: string;
  /** `repo` in `repo.find()`, `this.repo` → `this.repo`, `Money` in `Money.format()`. */
  receiver?: string;
  /** The argument list (or the node holding the arguments). */
  args?: Node | null;
}

export interface ImportDecl {
  target: string;
  wildcard?: boolean;
  /** A path relative to the importing file (JS/TS, Dart). */
  relative?: boolean;
}

/** UI facts a node states (SDD 05 §7); the walker adds the scope and the line. */
export type UiFact =
  | { kind: "renders"; name: string }
  | { kind: "route"; path: string; component?: string }
  | { kind: "navigates"; to: string };

export type Typed = [string, string] | [string, string, "class"];

/**
 * A node's place among its parent's children, passed by the walker: tree-sitter's sibling getters cost O(position),
 * so a spec that needs a neighbour (Dart bodies and calls, Kotlin leading annotations) reads it from here.
 */
export interface Siblings {
  kids: Node[];
  i: number;
}

/** The index of the named sibling before (step -1) or after (step 1) index j, or -1. */
export function namedAt(ctx: Siblings, j: number, step: 1 | -1): number {
  for (let k = j + step; k >= 0 && k < ctx.kids.length; k += step)
    if ((ctx.kids[k] as Node).isNamed) return k;
  return -1;
}

export interface Spec {
  lang: Lang;
  symbol(node: Node, ctx?: Siblings): SymbolDecl | null;
  call(node: Node, ctx?: Siblings): CallSite | null;
  imports(node: Node): ImportDecl[] | null;
  /** The package or namespace a declaration node names (Java, Kotlin, C#). */
  pkg?(node: Node): string | null;
  heritage?(node: Node): { extends: string[]; implements: string[] };
  annotations?(node: Node, ctx?: Siblings): Annotation[];
  /** `name → type` pairs a field, parameter or local declares (for typed receivers); "class" puts the pair on the
   * enclosing class (a TypeScript parameter property). */
  typed?(node: Node): Typed[] | null;
  strings: ReadonlySet<string>;
  comments: ReadonlySet<string>;
  decisions: ReadonlySet<string>;
  /** Named string constants (`static final String TOPIC = "orders";`, `const val`, `const string`, a top-level
   * `const T = "t"`): destination names resolve against the file's own constants. */
  stringConstant?(node: Node): [string, string][] | null;
  /** Named constants with a literal value (`static final double RATE = 0.025;`, a top-level `const X = 5`). */
  constant?(node: Node): [string, string][] | null;
  /** Components rendered, routes and navigation (React JSX and route objects). */
  ui?(node: Node): UiFact[] | null;
  /** Entry points: `main`, `@SpringBootApplication`… */
  entry?(node: Node, decl: SymbolDecl, annotations: Annotation[]): boolean;
}

// Helpers shared by the language specs.

/** A receiver's text when short; "…" for a long expression (never typed; copying it per call would be quadratic). */
export const receiverText = (n: Node | null | undefined): string =>
  !n ? "" : n.endIndex - n.startIndex > MAX_RECEIVER ? "…" : n.text;

export const field = (n: Node, name: string): Node | null => n.childForFieldName(name);
export const named = (n: Node): Node[] => n.namedChildren;
export const firstOfType = (n: Node, ...types: string[]): Node | undefined =>
  n.namedChildren.find((c) => types.includes(c.type));
export const ofType = (n: Node, ...types: string[]): Node[] =>
  n.namedChildren.filter((c) => types.includes(c.type));

/** `List<Account>` → `List`; `Account?` → `Account`; `a.b.Repo` → `Repo`. */
export function simpleType(t: string): string {
  const base = t.replace(/<.*$/s, "").replace(/[?![\]\s]/g, "");
  return base.slice(base.lastIndexOf(".") + 1);
}

/** A string literal's value when it has no interpolation (`"a${b}"`, `` `a${b}` ``, `$"a{b}"` are not literals). */
export function literalString(n: Node | null | undefined, spec: Spec): string | undefined {
  if (!n || !spec.strings.has(n.type)) return undefined;
  if (n.namedChildren.some((c) => /interpolat|substitution/.test(c.type))) return undefined;
  return stringValue(n.text, spec.lang);
}

/** Boolean operators count as decisions (cyclomatic complexity). */
export function isBooleanOp(n: Node): boolean {
  const op = n.childForFieldName("operator")?.type ?? n.child(1)?.type;
  return op === "&&" || op === "||";
}
