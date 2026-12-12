// E6's deterministic half (REQ-RE-003): libraries, modules (with metrics and cycles), services (endpoints, clients,
// links by path) and data (readers, writers, shared tables), written to .harness/re/deps/*.json with citations.
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { pathMatches, runDeps } from "../src/deps.js";
import { libraries } from "../src/manifests.js";
import { FIXTURES, put, scratch } from "./helpers.js";

describe("deps", () => {
  it("four levels from a three-module repository", async () => {
    const dir = scratch({ svc: join(FIXTURES, "java"), web: join(FIXTURES, "ts") });
    put(dir, "lib/package.json", '{ "name": "orders-lib" }\n');
    put(
      dir,
      "lib/src/index.ts",
      'import { findOrder } from "orders-web";\n\nexport function total() {\n  return 1;\n}\n',
    );
    put(
      dir,
      "web/src/remote.ts",
      'import { total } from "orders-lib";\n\nexport function remote(id: string) {\n  return fetch(`/orders/${id}`);\n}\n',
    );
    const { deps, written } = await runDeps(dir);
    expect(written).toEqual([
      ".harness/re/deps/libraries.json",
      ".harness/re/deps/modules.json",
      ".harness/re/deps/services.json",
      ".harness/re/deps/data.json",
      ".harness/re/deps/decomposition.json",
      ".harness/re/deps/diagrams/libraries.drawio",
      ".harness/re/deps/diagrams/modules.drawio",
      ".harness/re/deps/diagrams/services.drawio",
      ".harness/re/deps/diagrams/data.drawio",
    ]);
    expect(JSON.parse(readFileSync(join(dir, ".harness/re/deps/data.json"), "utf8"))).toEqual(
      deps.data,
    );

    expect(
      deps.libraries.libraries.map(
        (l) =>
          `${l.module} ${l.ecosystem} ${l.name}@${l.version} ${l.scope} ${l.source.file}:${l.source.startLine}`,
      ),
    ).toEqual([
      "module:svc maven org.springframework.boot:spring-boot-starter-web@3.3.0 compile svc/pom.xml:7",
      "module:web npm express@4.19.2 runtime web/package.json:4",
      "module:web npm vitest@2.0.0 dev web/package.json:5",
    ]);

    expect(
      deps.modules.edges.map((e) => `${e.from} -> ${e.to} imports=${e.imports} calls=${e.calls}`),
    ).toEqual([
      "module:lib -> module:web imports=1 calls=0",
      "module:web -> module:lib imports=1 calls=0",
    ]);
    expect(deps.modules.edges[0]?.citations).toEqual([
      { file: "lib/src/index.ts", startLine: 1, endLine: 1 },
    ]);
    expect(deps.modules.cycles).toEqual([["module:lib", "module:web"]]);
    expect(deps.modules.metrics).toEqual([
      { module: "module:.", afferent: 0, efferent: 0, instability: null },
      { module: "module:lib", afferent: 1, efferent: 1, instability: 0.5 },
      { module: "module:svc", afferent: 0, efferent: 0, instability: null },
      { module: "module:web", afferent: 1, efferent: 1, instability: 0.5 },
    ]);

    expect(deps.services.endpoints.map((e) => `${e.module} ${e.method} ${e.path}`)).toEqual([
      "module:svc GET /orders/{id}",
      "module:svc POST /orders",
      "module:web GET /orders/:id",
    ]);
    expect(
      deps.services.clients.map(
        (c) => `${c.module} ${c.method} ${c.url} ${c.callers.map((x) => x.symbol).join(",")}`,
      ),
    ).toEqual([
      "module:web GET /api/orders/{} symbol:web/src/orders.ts#OrderClient.load",
      "module:web GET /orders/{} symbol:web/src/remote.ts#remote",
    ]);
    expect(deps.services.links).toEqual([
      {
        client: "client:GET /orders/{}",
        endpoint:
          "endpoint:svc/src/main/java/com/acme/orders/OrderController.java#GET /orders/{id}",
        from: "module:web",
        to: "module:svc",
        confidence: "low",
      },
      {
        client: "client:GET /orders/{}",
        endpoint: "endpoint:web/src/server.ts#GET /orders/:id",
        from: "module:web",
        to: "module:web",
        confidence: "low",
      },
    ]);

    const orders = deps.data.tables.find((t) => t.table === "orders");
    expect(orders).toMatchObject({
      defined: { file: "svc/src/main/resources/schema.sql", startLine: 1 },
      modules: ["module:svc", "module:web"],
      shared: true,
    });
    expect(orders?.writers.map((w) => w.symbol)).toEqual([
      "symbol:svc/src/main/java/com/acme/orders/store/OrderStore.java#OrderStore.save",
    ]);
    expect(deps.data.tables.find((t) => t.table === "customers")).toMatchObject({
      defined: null,
      modules: ["module:svc"],
      shared: false,
    });
  });

  it("matches client URLs to endpoint paths by segment", () => {
    expect(pathMatches("https://api.example.com/orders/{}?x=1", "/orders/{id}")).toBe(true);
    expect(pathMatches("/orders/7", "/orders/:id")).toBe(true);
    expect(pathMatches("/orders", "/orders/{id}")).toBe(false);
    expect(pathMatches("/users/1", "/orders/{id}")).toBe(false);
  });
});

describe("manifests", () => {
  it("Gradle, .NET, pub, SwiftPM, Go and broken manifests", () => {
    const short = (file: string, text: string): string[] =>
      libraries(file, text, "m").map(
        (l) => `${l.ecosystem} ${l.name} ${l.version} ${l.scope} L${l.source.startLine}`,
      );
    expect(
      short(
        "build.gradle.kts",
        'dependencies {\n  implementation("g:a:1.0")\n  testImplementation("g:t")\n}\n',
      ),
    ).toEqual(["maven g:a 1.0 implementation L2", "maven g:t null testImplementation L3"]);
    expect(
      short(
        "A.csproj",
        '<PackageReference Include="Dapper" Version="2.1.35" />\n<PackageReference Include="X" />',
      ),
    ).toEqual(["nuget Dapper 2.1.35 runtime L1", "nuget X null runtime L2"]);
    expect(
      short(
        "pubspec.yaml",
        "name: a\ndependencies:\n  http: ^1.2.0\n  flutter:\n    sdk: flutter\ndev_dependencies:\n  test: '1.0'\nflutter:\n  uses: true\n",
      ),
    ).toEqual(["pub http ^1.2.0 runtime L3", "pub flutter null runtime L4", "pub test 1.0 dev L7"]);
    expect(
      short(
        "Package.swift",
        'dependencies: [.package(url: "https://github.com/apple/swift-log.git", from: "1.5.0")]',
      ),
    ).toEqual(["swiftpm swift-log 1.5.0 runtime L1"]);
    expect(
      short(
        "go.mod",
        "module x\n\nrequire (\n\tgithub.com/a/b v1.2.3\n)\nrequire golang.org/x/y v0.1.0\n",
      ),
    ).toEqual(["go github.com/a/b v1.2.3 runtime L4", "go golang.org/x/y v0.1.0 runtime L6"]);
    expect(short("pom.xml", "<dependency><artifactId>x</artifactId></dependency>")).toEqual([]);
    expect(short("package.json", "{ broken")).toEqual([]);
    expect(short("Cargo.toml", "[dependencies]\nx = 1\n")).toEqual([]);
  });
});
