import type { Confidence, Finding, GraphEdge, GraphNode, Lang } from "../types.js";

/**
 * Facts one file yields that need the rest of the repository to resolve (link.ts): calls, imports, supertypes,
 * SQL table uses and definitions, outbound HTTP calls. Stored per file, so an update re-parses only changed files.
 */
export type Ref =
  | {
      kind: "call";
      from: string;
      name: string;
      receiver?: string;
      receiverType?: string;
      line: number;
    }
  | {
      kind: "import";
      from: string;
      target: string;
      wildcard?: boolean;
      relative?: boolean;
      line: number;
    }
  | { kind: "extends" | "implements"; from: string; name: string; line: number }
  | {
      kind: "sql";
      from: string;
      op: "READS" | "WRITES";
      table: string;
      line: number;
      confidence: Confidence;
    }
  | {
      kind: "ddl";
      from: string;
      table: string;
      columns: { name: string; line: number }[];
      line: number;
      endLine: number;
    }
  | { kind: "http"; from: string; method: string; url: string; line: number }
  | {
      /** A business-rule candidate site (SDD 05 §6 step 1): a comparison or validation of a field against a literal,
       * a calculation with a numeric literal, a named constant. */
      kind: "rule";
      from: string;
      rule: "comparison" | "validation" | "calculation" | "constant";
      field: string;
      op?: string;
      value: string;
      line: number;
    }
  /** UI (SDD 05 §7): a component rendered (`<Header />`), a route (`<Route path element>`), a navigation (`<Link to>`,
   * `navigate("/x")`). */
  | { kind: "renders"; from: string; name: string; line: number }
  | { kind: "route"; from: string; path: string; component?: string; line: number }
  | { kind: "navigates"; from: string; to: string; line: number }
  /** Messaging (SDD 05 §4): a symbol publishes to or consumes from a topic or queue. No `name` when the destination is
   * not a literal or a constant of the same file (counted in gaps.unresolvedChannels, never guessed). */
  | {
      kind: "message";
      from: string;
      op: "PUBLISHES" | "CONSUMES";
      channel: "Topic" | "Queue";
      name?: string;
      broker: string;
      line: number;
      confidence: Confidence;
      /** Spring Cloud Stream: the name is a binding (its destination is configuration); RabbitMQ: an exchange. */
      binding?: true;
      exchange?: true;
    }
  /** An ORM entity (JPA `@Entity`, an EF Core class with `[Table]` or `[Column]`): its explicit table, if any, and its
   * columns. `unresolved` when the table name is written but not a literal or a same-file constant. */
  | {
      kind: "entity";
      from: string;
      name: string;
      orm: "jpa" | "ef";
      table?: string;
      /** JPA `@Entity(name)`: the default table name instead of the class name. */
      entityName?: string;
      unresolved?: true;
      columns: EntityColumn[];
      joinTables: { name: string; line: number }[];
      /** Column and join-table names written but not a literal or a same-file constant (left out, counted). */
      dropped?: number;
      line: number;
      endLine: number;
    }
  /** Data access through an ORM: a Spring Data repository of an entity, an EF Core `DbSet<T>` (with its property name,
   * EF's default table name). */
  | { kind: "ormSet"; from: string; entity: string; orm: "jpa" | "ef"; set?: string; line: number }
  /** EF Core `modelBuilder.Entity<T>().ToTable("name")`; no `table` when the name is not a literal. */
  | { kind: "ormTable"; from: string; entity: string; table?: string; line: number }
  /** A test case (its Test node is the file's): `cls` is the enclosing class, for naming-convention targets. */
  | { kind: "test"; from: string; cls?: string; line: number }
  /** A Gherkin scenario's `@rule:<id>` tag (characterisation tests, SDD 06). */
  | { kind: "ruleTag"; from: string; rule: string; line: number }
  /** Rule tags past the per-block cap of a feature file (counted in gaps.ruleTagsDropped). */
  | { kind: "tagsDropped"; from: string; count: number; line: number }
  /** A design token (a CSS custom property) defined, and a `var(--x)` use. */
  | { kind: "tokenDef"; from: string; name: string; value: string; line: number }
  | { kind: "tokenUse"; from: string; name: string; line: number; confidence: Confidence };

export interface EntityColumn {
  name: string;
  line: number;
  /** high: named by an annotation or attribute; medium: the field's name (the mapping's default). */
  explicit: boolean;
  /** A join column's target entity (its type). */
  joins?: string;
}

export interface FileFacts {
  file: string;
  language: Lang | "sql" | null;
  /** Java/Kotlin package, C# namespace. */
  pkg?: string;
  lines: number;
  /** Non-blank lines. */
  loc: number;
  /** Decision points + 1 per file (branches, loops, catches, boolean operators). */
  complexity: number;
  /** Syntax nodes the grammar could not parse. */
  errors: number;
  /** Subtrees past the walk's depth limit (not read), and call receivers too long to type (Gaps). */
  deepSubtrees: number;
  longReceivers: number;
  /** File-owned rows: the File node, symbols, endpoints, jobs; CONTAINS and EXPOSES edges. */
  nodes: GraphNode[];
  edges: GraphEdge[];
  refs: Ref[];
  findings: Finding[];
}
