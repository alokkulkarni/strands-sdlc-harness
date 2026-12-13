// M11 test 1 (REQ-RE-002): each language's extractor on a tiny fixture yields exactly these graph rows: symbols,
// calls, imports, endpoints, SQL reads and writes (and supertypes, jobs, tables, outbound HTTP clients). Every row carries
// its source span and confidence (SDD 05 §4): high = parser-derived, medium = resolved with scoping evidence.
import { join } from "node:path";
import { beforeAll, describe, expect, it } from "vitest";
import { extract } from "../src/pipeline.js";
import { FIXTURES, REPO_FIXTURES, type Row, edges, jsonl, nodes, scratch } from "./helpers.js";

const NODE_KINDS = ["Symbol", "Endpoint", "Job", "Table", "Column", "Client"];
const EDGE_KINDS = [
  "CALLS",
  "IMPORTS",
  "EXTENDS",
  "IMPLEMENTS",
  "READS",
  "WRITES",
  "EXPOSES",
  "CALLS_REMOTE",
];

const graphs = new Map<string, Row[]>();
beforeAll(async () => {
  for (const f of ["java", "kotlin", "csharp", "ts", "swift", "dart"]) {
    const dir = scratch(join(FIXTURES, f));
    await extract(dir);
    graphs.set(f, jsonl(dir));
  }
});
const rows = (f: string): Row[] => graphs.get(f) ?? [];

describe("Java (Spring): classes, constructor, methods, typed calls, an explicit import, supertypes in the package, @GetMapping/@PostMapping under @RequestMapping, SQL in literals, DDL", () => {
  it("nodes", () => {
    expect(nodes(rows("java"), ...NODE_KINDS)).toEqual([
      "Column column:orders.customer_id L4-4 high",
      "Column column:orders.id L2-2 high",
      "Column column:orders.item L3-3 high",
      "Endpoint/GET endpoint:src/main/java/com/acme/orders/OrderController.java#GET /orders/{id} L15-18 high",
      "Endpoint/POST endpoint:src/main/java/com/acme/orders/OrderController.java#POST /orders L20-23 high",
      "Symbol/class symbol:src/main/java/com/acme/orders/OrderController.java#OrderController L6-24 high",
      "Symbol/constructor symbol:src/main/java/com/acme/orders/OrderController.java#OrderController.OrderController L11-13 high",
      "Symbol/method symbol:src/main/java/com/acme/orders/OrderController.java#OrderController.create L20-23 high",
      "Symbol/method symbol:src/main/java/com/acme/orders/OrderController.java#OrderController.get L15-18 high",
      "Symbol/class symbol:src/main/java/com/acme/orders/store/BaseStore.java#BaseStore L3-5 high",
      "Symbol/interface symbol:src/main/java/com/acme/orders/store/BaseStore.java#Store L7-9 high",
      "Symbol/method symbol:src/main/java/com/acme/orders/store/BaseStore.java#Store.find L8-8 high",
      "Symbol/class symbol:src/main/java/com/acme/orders/store/OrderStore.java#OrderStore L3-17 high",
      "Symbol/method symbol:src/main/java/com/acme/orders/store/OrderStore.java#OrderStore.audit L16-16 high",
      "Symbol/method symbol:src/main/java/com/acme/orders/store/OrderStore.java#OrderStore.find L4-9 high",
      "Symbol/method symbol:src/main/java/com/acme/orders/store/OrderStore.java#OrderStore.save L11-14 high",
      "Table table:customers L8-8 medium",
      "Table table:orders L1-5 high",
    ]);
  });
  it("edges", () => {
    expect(edges(rows("java"), ...EDGE_KINDS)).toEqual([
      "CALLS symbol:src/main/java/com/acme/orders/OrderController.java#OrderController.create -> symbol:src/main/java/com/acme/orders/store/OrderStore.java#OrderStore.save L22-22 medium",
      "CALLS symbol:src/main/java/com/acme/orders/OrderController.java#OrderController.get -> symbol:src/main/java/com/acme/orders/store/OrderStore.java#OrderStore.find L17-17 medium",
      "CALLS symbol:src/main/java/com/acme/orders/store/OrderStore.java#OrderStore.save -> symbol:src/main/java/com/acme/orders/store/OrderStore.java#OrderStore.audit L13-13 medium",
      "EXPOSES symbol:src/main/java/com/acme/orders/OrderController.java#OrderController.create -> endpoint:src/main/java/com/acme/orders/OrderController.java#POST /orders L20-23 high",
      "EXPOSES symbol:src/main/java/com/acme/orders/OrderController.java#OrderController.get -> endpoint:src/main/java/com/acme/orders/OrderController.java#GET /orders/{id} L15-18 high",
      "EXTENDS symbol:src/main/java/com/acme/orders/store/OrderStore.java#OrderStore -> symbol:src/main/java/com/acme/orders/store/BaseStore.java#BaseStore L3-3 medium",
      "IMPLEMENTS symbol:src/main/java/com/acme/orders/store/OrderStore.java#OrderStore -> symbol:src/main/java/com/acme/orders/store/BaseStore.java#Store L3-3 medium",
      "IMPORTS file:src/main/java/com/acme/orders/OrderController.java -> file:src/main/java/com/acme/orders/store/OrderStore.java L3-3 high",
      "READS symbol:src/main/java/com/acme/orders/store/OrderStore.java#OrderStore.find -> table:customers L8-8 medium",
      "READS symbol:src/main/java/com/acme/orders/store/OrderStore.java#OrderStore.find -> table:orders L8-8 medium",
      "WRITES symbol:src/main/java/com/acme/orders/store/OrderStore.java#OrderStore.save -> table:orders L12-12 medium",
    ]);
  });
});

describe("Kotlin (Spring): leading class annotations, a typed constructor property, @Scheduled job, top-level main", () => {
  it("nodes", () => {
    expect(nodes(rows("kotlin"), ...NODE_KINDS)).toEqual([
      "Endpoint/GET endpoint:src/main/kotlin/com/acme/orders/OrderController.kt#GET /orders/{id} L8-9 high",
      "Job job:src/main/kotlin/com/acme/orders/store/OrderStore.kt#OrderStore.purge L9-10 high",
      "Symbol/class symbol:src/main/kotlin/com/acme/orders/OrderController.kt#OrderController L5-10 high",
      "Symbol/method symbol:src/main/kotlin/com/acme/orders/OrderController.kt#OrderController.get L8-9 high",
      "Symbol/class symbol:src/main/kotlin/com/acme/orders/store/OrderStore.kt#OrderStore L3-11 high",
      "Symbol/method symbol:src/main/kotlin/com/acme/orders/store/OrderStore.kt#OrderStore.find L4-7 high",
      "Symbol/method symbol:src/main/kotlin/com/acme/orders/store/OrderStore.kt#OrderStore.purge L9-10 high",
      "Symbol/function symbol:src/main/kotlin/com/acme/orders/store/OrderStore.kt#main L13-13 high",
      "Table table:orders L6-6 medium",
    ]);
  });
  it("edges", () => {
    expect(edges(rows("kotlin"), ...EDGE_KINDS)).toEqual([
      "CALLS symbol:src/main/kotlin/com/acme/orders/OrderController.kt#OrderController.get -> symbol:src/main/kotlin/com/acme/orders/store/OrderStore.kt#OrderStore.find L9-9 medium",
      "EXPOSES symbol:src/main/kotlin/com/acme/orders/OrderController.kt#OrderController.get -> endpoint:src/main/kotlin/com/acme/orders/OrderController.kt#GET /orders/{id} L8-9 high",
      "IMPORTS file:src/main/kotlin/com/acme/orders/OrderController.kt -> file:src/main/kotlin/com/acme/orders/store/OrderStore.kt L3-3 high",
      "READS symbol:src/main/kotlin/com/acme/orders/store/OrderStore.kt#OrderStore.find -> table:orders L6-6 medium",
      "WRITES symbol:src/main/kotlin/com/acme/orders/store/OrderStore.kt#OrderStore.purge -> table:orders L10-10 medium",
    ]);
  });
});

describe('C# (ASP.NET): [Route("api/[controller]")] + [HttpGet], a minimal-API MapGet, a namespace using, an interface by convention', () => {
  it("nodes", () => {
    expect(nodes(rows("csharp"), ...NODE_KINDS)).toEqual([
      "Endpoint/GET endpoint:OrdersController.cs#GET /api/orders/{id} L14-15 high",
      "Endpoint/GET endpoint:Program.cs#GET /health L2-2 high",
      "Symbol/interface symbol:Data/OrderStore.cs#IOrderStore L8-11 high",
      "Symbol/method symbol:Data/OrderStore.cs#IOrderStore.Find L10-10 high",
      "Symbol/class symbol:Data/OrderStore.cs#OrderStore L3-6 high",
      "Symbol/method symbol:Data/OrderStore.cs#OrderStore.Find L5-5 high",
      "Symbol/class symbol:OrdersController.cs#OrdersController L6-16 high",
      "Symbol/method symbol:OrdersController.cs#OrdersController.Get L14-15 high",
      "Symbol/constructor symbol:OrdersController.cs#OrdersController.OrdersController L12-12 high",
      "Table table:orders L5-5 medium",
    ]);
  });
  it("edges", () => {
    expect(edges(rows("csharp"), ...EDGE_KINDS)).toEqual([
      "CALLS symbol:OrdersController.cs#OrdersController.Get -> symbol:Data/OrderStore.cs#OrderStore.Find L15-15 medium",
      "EXPOSES file:Program.cs -> endpoint:Program.cs#GET /health L2-2 high",
      "EXPOSES symbol:OrdersController.cs#OrdersController.Get -> endpoint:OrdersController.cs#GET /api/orders/{id} L14-15 high",
      "IMPLEMENTS symbol:Data/OrderStore.cs#OrderStore -> symbol:Data/OrderStore.cs#IOrderStore L3-3 high",
      "READS symbol:Data/OrderStore.cs#OrderStore.Find -> table:orders L5-5 medium",
    ]);
  });
});

describe("TypeScript, TSX and JavaScript: relative imports (with and without extension), an Express route, fetch, this-calls, a typed local", () => {
  it("nodes", () => {
    expect(nodes(rows("ts"), ...NODE_KINDS)).toEqual([
      "Client/GET client:GET /api/orders/{} L9-9 medium",
      "Endpoint/GET endpoint:src/server.ts#GET /orders/:id L6-8 medium",
      "Symbol/function symbol:src/Page.tsx#Page L3-7 high",
      "Symbol/class symbol:src/db.js#BaseClient L3-3 high",
      "Symbol/class symbol:src/orders.ts#OrderClient L7-15 high",
      "Symbol/method symbol:src/orders.ts#OrderClient.load L8-10 high",
      "Symbol/method symbol:src/orders.ts#OrderClient.reload L12-14 high",
      "Symbol/function symbol:src/orders.ts#findOrder L3-5 high",
      "Table table:orders L4-4 medium",
    ]);
  });
  it("edges", () => {
    expect(edges(rows("ts"), ...EDGE_KINDS)).toEqual([
      "CALLS file:src/server.ts -> symbol:src/orders.ts#findOrder L7-7 medium",
      "CALLS symbol:src/Page.tsx#Page -> symbol:src/orders.ts#OrderClient.load L5-5 medium",
      "CALLS symbol:src/orders.ts#OrderClient.reload -> symbol:src/orders.ts#OrderClient.load L13-13 medium",
      "CALLS_REMOTE symbol:src/orders.ts#OrderClient.load -> client:GET /api/orders/{} L9-9 medium",
      "EXPOSES file:src/server.ts -> endpoint:src/server.ts#GET /orders/:id L6-8 medium",
      "EXTENDS symbol:src/orders.ts#OrderClient -> symbol:src/db.js#BaseClient L7-7 medium",
      "IMPORTS file:src/Page.tsx -> file:src/orders.ts L1-1 high",
      "IMPORTS file:src/orders.ts -> file:src/db.js L1-1 high",
      "IMPORTS file:src/server.ts -> file:src/orders.ts L2-2 high",
      "READS symbol:src/orders.ts#findOrder -> table:orders L4-4 medium",
    ]);
  });
});

describe("Swift: protocol conformance, init, a typed property receiver, URL(string:)", () => {
  it("nodes", () => {
    expect(nodes(rows("swift"), ...NODE_KINDS)).toEqual([
      "Client/ANY client:ANY https://api.example.com/v1/orders L22-22 medium",
      "Client/GET client:GET /orders/{} L16-16 medium",
      "Symbol/struct symbol:Sources/Orders/OrderStore.swift#ApiClient L20-25 high",
      "Symbol/method symbol:Sources/Orders/OrderStore.swift#ApiClient.get L21-24 high",
      "Symbol/class symbol:Sources/Orders/OrderStore.swift#OrderStore L7-18 high",
      "Symbol/method symbol:Sources/Orders/OrderStore.swift#OrderStore.find L14-17 high",
      "Symbol/constructor symbol:Sources/Orders/OrderStore.swift#OrderStore.init L10-12 high",
      "Symbol/protocol symbol:Sources/Orders/OrderStore.swift#Store L3-5 high",
      "Symbol/method symbol:Sources/Orders/OrderStore.swift#Store.find L4-4 high",
    ]);
  });
  it("edges", () => {
    expect(edges(rows("swift"), ...EDGE_KINDS)).toEqual([
      "CALLS symbol:Sources/Orders/OrderStore.swift#OrderStore.find -> symbol:Sources/Orders/OrderStore.swift#ApiClient.get L16-16 medium",
      "CALLS_REMOTE symbol:Sources/Orders/OrderStore.swift#ApiClient.get -> client:ANY https://api.example.com/v1/orders L22-22 medium",
      "CALLS_REMOTE symbol:Sources/Orders/OrderStore.swift#OrderStore.find -> client:GET /orders/{} L16-16 medium",
      "IMPLEMENTS symbol:Sources/Orders/OrderStore.swift#OrderStore -> symbol:Sources/Orders/OrderStore.swift#Store L7-7 high",
    ]);
  });
});

describe("Dart: a method body as the signature's sibling, implements, a typed parameter, http.get(Uri.parse(…))", () => {
  it("nodes", () => {
    expect(nodes(rows("dart"), ...NODE_KINDS)).toEqual([
      "Client/GET client:GET https://api.example.com/orders/{} L10-10 medium",
      "Symbol/function symbol:lib/main.dart#main L3-5 high",
      "Symbol/function symbol:lib/main.dart#show L7-9 high",
      "Symbol/class symbol:lib/orders.dart#HttpOrderRepository L7-13 high",
      "Symbol/method symbol:lib/orders.dart#HttpOrderRepository.fetch L9-12 high",
      "Symbol/class symbol:lib/orders.dart#OrderRepository L3-5 high",
      "Symbol/method symbol:lib/orders.dart#OrderRepository.fetch L4-4 high",
    ]);
  });
  it("edges", () => {
    expect(edges(rows("dart"), ...EDGE_KINDS)).toEqual([
      "CALLS symbol:lib/main.dart#main -> symbol:lib/main.dart#show L4-4 medium",
      "CALLS symbol:lib/main.dart#show -> symbol:lib/orders.dart#OrderRepository.fetch L8-8 medium",
      "CALLS_REMOTE symbol:lib/orders.dart#HttpOrderRepository.fetch -> client:GET https://api.example.com/orders/{} L10-10 medium",
      "IMPLEMENTS symbol:lib/orders.dart#HttpOrderRepository -> symbol:lib/orders.dart#OrderRepository L7-7 high",
      "IMPORTS file:lib/main.dart -> file:lib/orders.dart L1-1 high",
    ]);
  });
});

describe("structure and properties", () => {
  it("CONTAINS runs repo → module → file → symbol → member, and table → column", () => {
    const java = edges(rows("java"), "CONTAINS");
    expect(java).toContain("CONTAINS repo:. -> module:. L1-13 high");
    expect(java).toContain(
      "CONTAINS module:. -> file:src/main/java/com/acme/orders/store/OrderStore.java L1-17 high",
    );
    expect(java).toContain(
      "CONTAINS file:src/main/java/com/acme/orders/store/OrderStore.java -> symbol:src/main/java/com/acme/orders/store/OrderStore.java#OrderStore L3-17 high",
    );
    expect(java).toContain("CONTAINS table:orders -> column:orders.item L3-3 high");
    // The module is the build manifest's directory; its node cites the manifest.
    expect(rows("java").find((r) => r.id === "module:.")).toMatchObject({
      kind: "Module",
      source: { file: "pom.xml", startLine: 1, endLine: 13 },
      props: { system: "maven" },
    });
  });

  it("qualified names carry the package; entry points and jobs are marked", () => {
    const java = rows("java").find((r) => r.id?.endsWith("#OrderStore.find"));
    expect(java).toMatchObject({
      qualifiedName: "com.acme.orders.store.OrderStore.find",
      parent: expect.stringMatching(/#OrderStore$/),
    });
    expect(rows("kotlin").find((r) => r.id?.endsWith("#main"))?.props).toEqual({ entry: true });
    expect(rows("kotlin").find((r) => r.kind === "Job")?.props).toEqual({
      schedule: "0 0 * * * *",
    });
    expect(rows("dart").find((r) => r.id === "symbol:lib/main.dart#main")?.props).toEqual({
      entry: true,
    });
  });

  it("every node and edge has a source span and a confidence", () => {
    for (const f of graphs.keys())
      for (const r of rows(f).filter((x) => x.type !== "finding")) {
        expect(r.source, JSON.stringify(r)).toMatchObject({
          file: expect.any(String),
          startLine: expect.any(Number),
        });
        expect(["high", "medium", "low"]).toContain(r.confidence);
      }
  });
});

describe("the M09 fixtures (integration)", () => {
  it("sample-java-service: GET /api/accounts/{id} → findById → READS account (defined in schema.sql)", async () => {
    const dir = scratch(join(REPO_FIXTURES, "sample-java-service"));
    await extract(dir);
    const g = jsonl(dir);
    const base = "src/main/java/com/example/accounts";
    expect(nodes(g, "Endpoint")).toEqual([
      `Endpoint/GET endpoint:${base}/AccountController.java#GET /api/accounts/{id} L18-21 high`,
    ]);
    expect(edges(g, "CALLS", "READS")).toEqual([
      `CALLS symbol:${base}/AccountController.java#AccountController.get -> symbol:${base}/AccountRepository.java#AccountRepository.findById L20-20 medium`,
      `READS symbol:${base}/AccountRepository.java#AccountRepository.findById -> table:account L17-17 medium`,
    ]);
    expect(nodes(g, "Table")).toEqual(["Table table:account L1-6 high"]);
    expect(
      g.find((r) => r.id === `symbol:${base}/AccountsApplication.java#AccountsApplication`)?.props,
    ).toEqual({
      annotations: ["SpringBootApplication"],
      entry: true,
    });
  });

  it("sample-react-web: fetchAccount → CALLS_REMOTE GET /api/accounts/{}", async () => {
    const dir = scratch(join(REPO_FIXTURES, "sample-react-web"));
    await extract(dir);
    const g = jsonl(dir);
    expect(edges(g, "CALLS_REMOTE")).toEqual([
      "CALLS_REMOTE symbol:src/api.ts#fetchAccount -> client:GET /api/accounts/{} L19-19 medium",
    ]);
    expect(edges(g, "CALLS")).toContain(
      "CALLS symbol:src/AccountPage.tsx#AccountPage -> symbol:src/api.ts#fetchAccount L15-15 medium",
    );
  });
});
