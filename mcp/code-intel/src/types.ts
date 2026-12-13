// The code graph's vocabulary (SDD 05 §4): node and edge types, every row with a source span and a confidence.

export const NODE_KINDS = [
  "Repo",
  "Module",
  "File",
  "Symbol",
  "Endpoint",
  "Client",
  "Topic",
  "Queue",
  "Job",
  "Table",
  "Column",
  "Screen",
  "Component",
  "Token",
  "Rule",
  "Test",
] as const;
export type NodeKind = (typeof NODE_KINDS)[number];

export const EDGE_KINDS = [
  "CONTAINS",
  "IMPORTS",
  "CALLS",
  "IMPLEMENTS",
  "EXTENDS",
  "DEPENDS_ON",
  "EXPOSES",
  "CALLS_REMOTE",
  "PUBLISHES",
  "CONSUMES",
  "READS",
  "WRITES",
  "RENDERS",
  "NAVIGATES_TO",
  "USES_TOKEN",
  "IMPLEMENTS_RULE",
  "TESTED_BY",
] as const;
export type EdgeKind = (typeof EDGE_KINDS)[number];

/** high = parser-derived; medium = resolved by names with scoping evidence; low = inferred (SDD 05 §4, ADR-0008). */
export type Confidence = "high" | "medium" | "low";

/** A file and a 1-based, inclusive line range. Repo-wide nodes (Repo, an implicit root Module) use lines 0–0. */
export interface Span {
  file: string;
  startLine: number;
  endLine: number;
}

export type SymbolKind =
  | "class"
  | "interface"
  | "enum"
  | "record"
  | "struct"
  | "object"
  | "protocol"
  | "function"
  | "method"
  | "constructor";

export interface GraphNode {
  id: string;
  kind: NodeKind;
  /** Symbol: class, function, method…; Endpoint/Client: the HTTP method. */
  subkind?: string;
  name: string;
  qualifiedName?: string;
  /** The enclosing symbol (members) or file (top-level symbols). */
  parent?: string;
  source: Span;
  confidence: Confidence;
  props?: Record<string, unknown>;
}

export interface GraphEdge {
  kind: EdgeKind;
  from: string;
  to: string;
  source: Span;
  confidence: Confidence;
  props?: Record<string, unknown>;
}

/** Untrusted content that looks like instructions (REQ-RE-010): reported, never acted on. */
export interface Finding {
  rule: string;
  file: string;
  startLine: number;
  endLine: number;
  /** The matching text, truncated: data, never instructions. */
  text: string;
}

/**
 * Where the graph is incomplete: each bound that dropped something, counted (agents and the citations gate read it).
 * ambiguousNames: class names left unresolved past the candidate cap; ambiguousCalls: calls with too many targets,
 * left unlinked; deepSubtrees: syntax subtrees past the walk's depth limit, not read; longReceivers: call receivers
 * too long to type; unresolvedChannels: topic and queue names that are neither a string literal nor a constant of the
 * same file (a `${placeholder}`, another file's constant, an expression), left without a Topic or Queue; unresolvedEntities:
 * ORM names left out (a repository whose entity is no @Entity of the repository, a table, column or join-table name
 * that is not a literal or a same-file constant); testTargetsDropped: code-under-test targets of a test file past the cap, left without TESTED_BY;
 * ruleTagsDropped: Gherkin `@rule:` tags past the per-block cap (or tagging no scenario), left without IMPLEMENTS_RULE.
 */
export interface Gaps {
  ambiguousNames: number;
  ambiguousCalls: number;
  deepSubtrees: number;
  longReceivers: number;
  unresolvedChannels: number;
  unresolvedEntities: number;
  testTargetsDropped: number;
  ruleTagsDropped: number;
}

export type Lang =
  "java" | "kotlin" | "csharp" | "typescript" | "tsx" | "javascript" | "swift" | "dart";
