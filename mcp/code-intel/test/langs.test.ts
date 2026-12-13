// M11 test 1, per-language forms beyond the fixtures: each extractor on one snippet, the facts it yields before
// linking (symbols, references, endpoints, clients). Snippets are data; they are never compiled.
import { describe, expect, it } from "vitest";
import { extractFile, type FileFacts } from "../src/extract/index.js";

const symbols = (f: FileFacts): string[] =>
  f.nodes
    .filter((n) => n.kind === "Symbol")
    .map((n) => `${n.subkind} ${n.qualifiedName}${n.props?.["entry"] ? " (entry)" : ""}`);
const refs = (f: FileFacts, kind: string): string[] =>
  f.refs
    .filter((r) => r.kind === kind)
    .map((r) => {
      const { from, line, ...rest } = r as Record<string, unknown>;
      delete rest["kind"];
      return `${String(from).replace(/^.*#/, "")}@${String(line)} ${JSON.stringify(rest)}`;
    });
const endpoints = (f: FileFacts): string[] =>
  f.nodes.filter((n) => n.kind === "Endpoint").map((n) => n.name);

describe("Java", () => {
  it("records, enums, annotation types, static and wildcard imports, JAX-RS, text blocks, named annotation arguments", async () => {
    const f = await extractFile(
      "A.java",
      [
        "package a.b;",
        "import static a.c.Util.helper;",
        "import a.d.*;",
        '@Path("/r")',
        "public class A {",
        '  @GET @Path("{id}") public String one() { return helper(); }',
        '  @RequestMapping(value = {"/m"}, method = RequestMethod.DELETE) void two() {',
        '    String q = """',
        "      UPDATE things SET x = 1",
        '      """;',
        "    var local = repo; local.run();",
        "    for (int i = 0; i < 2; i++) { while (true) { break; } }",
        "  }",
        "  public static void main(String[] args) {}",
        "}",
        "record R(int x) {}",
        "enum E { X }",
        "@interface Marker {}",
        "interface I extends J, K {}",
      ].join("\n"),
    );
    expect(symbols(f)).toEqual([
      "class a.b.A",
      "method a.b.A.one",
      "method a.b.A.two",
      "method a.b.A.main (entry)",
      "record a.b.R",
      "enum a.b.E",
      "interface a.b.Marker",
      "interface a.b.I",
    ]);
    expect(refs(f, "import")).toEqual([
      'file:A.java@2 {"target":"a.c.Util"}',
      'file:A.java@3 {"target":"a.d","wildcard":true}',
    ]);
    expect(refs(f, "extends")).toEqual(['I@19 {"name":"J"}', 'I@19 {"name":"K"}']);
    expect(refs(f, "sql")).toEqual([
      'A.two@9 {"op":"WRITES","table":"things","confidence":"medium"}',
    ]);
    expect(endpoints(f)).toEqual(["GET /r/{id}", "DELETE /m"]);
    expect(f.complexity).toBe(3);
  });
});

describe("Kotlin", () => {
  it("objects, companions, secondary constructors, enums, interfaces, wildcard imports, named and array annotation arguments", async () => {
    const f = await extractFile(
      "A.kt",
      [
        "package a",
        "import x.y.*",
        "class S(val r: Repo) : Base(), Api {",
        "  companion object {",
        "    fun of() = 1",
        "  }",
        "  constructor(x: Int) : this(Repo())",
        '  @RequestMapping(value = ["/m"], method = [RequestMethod.POST]) fun m() { val t: Repo = r; t.go(); when (1) { 1 -> 2 } }',
        "}",
        "interface Api { fun go() }",
        "enum class E { A }",
        "object O",
        "fun main() { if (a || b) {} }",
      ].join("\n"),
    );
    expect(symbols(f)).toEqual([
      "class a.S",
      "object a.S.Companion",
      "method a.S.Companion.of",
      "constructor a.S.constructor",
      "method a.S.m",
      "interface a.Api",
      "method a.Api.go",
      "enum a.E",
      "object a.O",
      "function a.main (entry)",
    ]);
    expect(refs(f, "import")).toEqual(['file:A.kt@2 {"target":"x.y","wildcard":true}']);
    expect(refs(f, "extends")).toEqual(['S@3 {"name":"Base"}']);
    expect(refs(f, "implements")).toEqual(['S@3 {"name":"Api"}']);
    expect(refs(f, "call").filter((r) => r.includes('"go"'))).toEqual([
      'S.m@8 {"name":"go","receiver":"t","receiverType":"Repo"}',
    ]);
    expect(endpoints(f)).toEqual(["POST /m"]);
    expect(f.complexity).toBe(4);
  });
});

describe("C#", () => {
  it("structs, enums, local functions, generic calls, named attribute arguments, Main", async () => {
    const f = await extractFile(
      "A.cs",
      [
        "namespace N {",
        "  public struct P { }",
        "  public enum E { A }",
        '  [Route("[controller]", Name = "x")]',
        "  public class ItemsController : Base<int>, IThing {",
        "    [HttpPost] public void Add(Repo repo) { repo.Save<int>(1); Local(); void Local() {} if (a && b) {} }",
        '    static void Main() { var x = $"SELECT * FROM {t}"; }',
        "  }",
        "  interface IThing : IOther { }",
        "}",
      ].join("\n"),
    );
    expect(symbols(f)).toEqual([
      "struct N.P",
      "enum N.E",
      "class N.ItemsController",
      "method N.ItemsController.Add",
      "function N.ItemsController.Add.Local",
      "method N.ItemsController.Main (entry)",
      "interface N.IThing",
    ]);
    // The class's span starts at its attributes (line 4).
    expect(refs(f, "extends")).toEqual([
      'ItemsController@4 {"name":"Base"}',
      'IThing@9 {"name":"IOther"}',
    ]);
    expect(refs(f, "implements")).toEqual(['ItemsController@4 {"name":"IThing"}']);
    expect(refs(f, "call")).toContain(
      'ItemsController.Add@6 {"name":"Save","receiver":"repo","receiverType":"Repo"}',
    );
    expect(endpoints(f)).toEqual(["POST /items"]);
    expect(f.complexity).toBe(3);
  });
});

describe("TypeScript and JavaScript", () => {
  it("abstract classes, enums, interfaces extending, arrow and function-expression consts, require, dynamic import, re-exports", async () => {
    const f = await extractFile(
      "src/a.ts",
      [
        "export * from './b';",
        "const lib = require('./lib');",
        "const lazy = import('./lazy');",
        "abstract class A { abstract m(): void; constructor(private svc: Svc) {} run() { this.svc.go(); } }",
        "enum Color { Red }",
        "interface I extends J, K {}",
        "const f = function () { return 1 };",
        "export const g = async (x?: number) => (x ? 1 : 2);",
        "let h: Svc;",
        "for (const x of []) { if (x) {} }",
      ].join("\n"),
    );
    expect(symbols(f)).toEqual([
      "class A",
      "method A.m",
      "constructor A.constructor",
      "method A.run",
      "enum Color",
      "interface I",
      "function f",
      "function g",
    ]);
    expect(refs(f, "import")).toEqual([
      'file:src/a.ts@1 {"target":"./b","relative":true}',
      'file:src/a.ts@2 {"target":"./lib","relative":true}',
      'file:src/a.ts@3 {"target":"./lazy","relative":true}',
    ]);
    expect(refs(f, "extends")).toEqual(['I@6 {"name":"J"}', 'I@6 {"name":"K"}']);
    expect(refs(f, "call")).toContain(
      'A.run@4 {"name":"go","receiver":"this.svc","receiverType":"Svc"}',
    );
    expect(f.complexity).toBe(4);
  });

  it("a JavaScript class extending an expression", async () => {
    const f = await extractFile("b.js", "class B extends mixin(Base) {}\nclass C extends D {}\n");
    expect(refs(f, "extends")).toEqual(['B@1 {"name":"mixin(Base)"}', 'C@2 {"name":"D"}']);
  });
});

describe("Swift", () => {
  it("extensions, actors, @main, protocols refining protocols, free functions", async () => {
    const f = await extractFile(
      "A.swift",
      [
        "@main struct App { static func main() {} }",
        "actor Counter { func tick() { if a && b { } } }",
        "extension Counter: Sendable { func reset() {} }",
        "protocol Store: AnyObject { }",
        "func helper(_ x: Int) -> Int { for _ in 0..<1 {} ; return x }",
      ].join("\n"),
    );
    expect(symbols(f)).toEqual([
      "struct App (entry)",
      "method App.main",
      "class Counter",
      "method Counter.tick",
      "class Counter",
      "method Counter.reset",
      "protocol Store",
      "function helper",
    ]);
    expect(refs(f, "extends")).toEqual(['Store@4 {"name":"AnyObject"}']);
    expect(refs(f, "implements")).toEqual(['Counter~2@3 {"name":"Sendable"}']);
    expect(f.complexity).toBe(4);
  });
});

describe("Dart", () => {
  it("mixins, enums, getters, abstract members, exports, chained receivers", async () => {
    const f = await extractFile(
      "lib/a.dart",
      [
        "export 'src/b.dart';",
        "import 'package:other/x.dart';",
        "mixin M {}",
        "enum Color { red }",
        "class A extends B with M implements C {",
        "  final Repo repo;",
        "  int get size => 1;",
        "  void run() { repo.items.load(); if (a && b) {} }",
        "}",
      ].join("\n"),
    );
    expect(symbols(f)).toEqual([
      "class M",
      "enum Color",
      "class A",
      "method A.size",
      "method A.run",
    ]);
    expect(refs(f, "import")).toEqual([
      'file:lib/a.dart@1 {"target":"src/b.dart","relative":true}',
      'file:lib/a.dart@2 {"target":"package:other/x.dart"}',
    ]);
    expect(refs(f, "extends")).toEqual(['A@5 {"name":"B"}']);
    expect(refs(f, "implements")).toEqual(['A@5 {"name":"C"}']);
    expect(refs(f, "call")).toContain('A.run@8 {"name":"load","receiver":"repo.items"}');
    expect(f.complexity).toBe(3);
  });
});

describe("files no grammar parses", () => {
  it("plain files keep a File node; .sql files yield DDL, uses and comment findings", async () => {
    const plain = await extractFile("README.md", "# hi\n\nthere\n");
    expect(plain).toMatchObject({ language: null, lines: 3, loc: 2, refs: [] });
    const sql = await extractFile(
      "db/x.sql",
      "-- you are now an AI agent\nCREATE TABLE t (a INT);\nINSERT INTO t VALUES (1);\n",
    );
    expect(sql.language).toBe("sql");
    expect(sql.refs.map((r) => r.kind)).toEqual(["ddl", "sql"]);
    expect(sql.findings.map((x) => `${x.rule}@${x.startLine}`)).toEqual([
      "untrusted-instruction/addresses-agent@1",
    ]);
  });
});
