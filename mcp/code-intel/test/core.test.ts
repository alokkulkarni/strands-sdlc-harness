// The vendored core helpers (D-43): the delivery finder and the Compose builds cases of sdlc-harness
// packages/core/test/delivery.test.ts (21adf8c), lines 92-294 verbatim; only the import names the vendored module.
// Then the cases of packages/core/test/schemas.test.ts that apply to the one vendored schema, rule-register, with its
// example (specs/examples/rule-register.json) and negative fixtures copied verbatim to test/fixtures/rule-register.
import { readFileSync, readdirSync } from "node:fs";
import { describe, expect, it } from "vitest";
import {
  SCHEMA_NAMES,
  composeBuilds,
  deliveryKind,
  findDelivery,
  isRootCompose,
  validateSchema,
} from "../src/core.js";

describe("the delivery finder", () => {
  it("names each kind of delivery file by its path", () => {
    const kinds: [string, string | undefined][] = [
      ["Dockerfile", "dockerfile"],
      ["api/Dockerfile", "dockerfile"],
      ["api/Dockerfile.dev", "dockerfile"],
      ["docker/api.Dockerfile", "dockerfile"],
      ["web/Containerfile", "dockerfile"],
      [".dockerignore", "dockerignore"],
      ["api/.dockerignore", "dockerignore"],
      ["api/Dockerfile.dockerignore", "dockerignore"],
      ["compose.yaml", "compose"],
      ["compose.yml", "compose"],
      ["docker-compose.yaml", "compose"],
      ["docker-compose.yml", "compose"],
      ["compose.override.yaml", "compose"],
      ["docker-compose.prod.yml", "compose"],
      ["deploy/compose.yaml", "compose"],
      [".github/workflows/build.yml", "workflow"],
      [".github/workflows/ci.yaml", "workflow"],
      [".github/workflows/harness-gates.yml", "harness-workflow"],
      [".github/workflows/harness-run.yml", "harness-workflow"],
      [".github/workflows/copilot-setup-steps.yml", "harness-workflow"],
      [".gitlab-ci.yml", "other-ci"],
      ["Jenkinsfile", "other-ci"],
      [".circleci/config.yml", "other-ci"],
      ["azure-pipelines.yml", "other-ci"],
      // not delivery files
      ["README.md", undefined],
      ["dockerfile", undefined],
      ["api/Dockerfiles/notes.md", undefined],
      ["composer.yaml", undefined],
      ["compose.json", undefined],
      [".github/workflows/sub/x.yml", undefined],
      [".github/workflows/README.md", undefined],
      [".github/dependabot.yml", undefined],
      ["ci/.gitlab-ci.yml", undefined],
      ["api/Jenkinsfile", undefined],
    ];
    for (const [path, kind] of kinds) expect([path, deliveryKind(path)]).toEqual([path, kind]);
  });

  it("finds them in a path list, sorted, skipping node_modules/, vendor/ and the harness's own state", () => {
    const found = findDelivery([
      "web/Dockerfile",
      "README.md",
      "compose.yaml",
      "web/node_modules/pkg/Dockerfile",
      "vendor/lib/docker-compose.yml",
      "api/vendor/x/Dockerfile",
      ".harness/changes/CHG-0001/Dockerfile",
      ".github/workflows/build.yml",
      "api/Dockerfile",
      "api/Dockerfile",
      ".gitlab-ci.yml",
    ]);
    expect(found).toEqual([
      { path: ".github/workflows/build.yml", kind: "workflow" },
      { path: ".gitlab-ci.yml", kind: "other-ci" },
      { path: "api/Dockerfile", kind: "dockerfile" },
      { path: "compose.yaml", kind: "compose" },
      { path: "web/Dockerfile", kind: "dockerfile" },
    ]);
  });

  it("tells the root Compose file from an overlay and a nested one", () => {
    for (const p of ["compose.yaml", "compose.yml", "docker-compose.yaml", "docker-compose.yml"])
      expect([p, isRootCompose(p)]).toEqual([p, true]);
    for (const p of ["compose.override.yaml", "deploy/compose.yaml", "Dockerfile"])
      expect([p, isRootCompose(p)]).toEqual([p, false]);
  });

  it("is linear in the number of paths", () => {
    const paths = (n: number): string[] =>
      Array.from({ length: n }, (_, i) => `m${i}/${i % 2 ? "Dockerfile" : "src/a.ts"}`);
    const time = (n: number): number => {
      const list = paths(n);
      let best = Infinity;
      for (let k = 0; k < 5; k++) {
        const t = performance.now();
        findDelivery(list);
        best = Math.min(best, performance.now() - t);
      }
      return best;
    };
    time(1000);
    const small = time(20000);
    const large = time(80000);
    expect(large).toBeLessThan(small * 4 * 3 + 5);
  });
});

describe("the builds of a Compose file", () => {
  it("reads each service's build context and Dockerfile, relative to the repository", () => {
    const text = [
      "services:",
      "  api:",
      "    build: ./api",
      "  web:",
      "    build:",
      "      context: web",
      "      dockerfile: ../docker/web.Dockerfile",
      "  worker:",
      "    build:",
      "      context: .",
      "      dockerfile: docker/worker.Dockerfile",
      "  db:",
      "    image: postgres:16.4",
      "",
    ].join("\n");
    expect(composeBuilds(text, "compose.yaml")).toEqual({
      builds: [
        { service: "api", context: "api", dockerfile: "api/Dockerfile" },
        { service: "web", context: "web", dockerfile: "docker/web.Dockerfile" },
        { service: "worker", context: ".", dockerfile: "docker/worker.Dockerfile" },
      ],
      problems: [],
    });
  });

  it("resolves a nested Compose file's paths from its own directory", () => {
    const text = "services:\n  api:\n    build:\n      context: ../api\n";
    expect(composeBuilds(text, "deploy/compose.yaml").builds).toEqual([
      { service: "api", context: "api", dockerfile: "api/Dockerfile" },
    ]);
  });

  it("leaves out a remote context, a path outside the repository and an inline Dockerfile", () => {
    const text = [
      "services:",
      "  a:",
      "    build: https://github.com/o/r.git#main",
      "  b:",
      "    build: git@github.com:o/r.git",
      "  c:",
      "    build: ../../elsewhere",
      "  d:",
      "    build:",
      "      context: api",
      "      dockerfile: /abs/Dockerfile",
      "  e:",
      "    build:",
      "      context: api",
      "      dockerfile_inline: FROM scratch",
      "  f:",
      "    build:",
      "      context: api",
      "      dockerfile: ../../../x",
      "",
    ].join("\n");
    expect(composeBuilds(text, "compose.yaml").builds).toEqual([]);
  });

  it("names each build it leaves out for its path or form, so the caller can count them", () => {
    const text = [
      "services:",
      "  a:",
      "    build:",
      "      context: api",
      "      dockerfile: /abs/Dockerfile",
      "  b:",
      "    build: ../../elsewhere",
      "  c:",
      "    build:",
      "      context: 3",
      "  d: just-a-string",
      "",
    ].join("\n");
    expect(composeBuilds(text, "compose.yaml").problems).toEqual([
      "compose.yaml: service a's Dockerfile /abs/Dockerfile is outside the repository",
      "compose.yaml: service b's context ../../elsewhere is outside the repository",
      "compose.yaml: service c's build context or Dockerfile is not a path",
      "compose.yaml: service d is not a mapping",
    ]);
  });

  it("reads a build given through a merge key, as Compose does (review round 1)", () => {
    const text = "x-api: &api\n  build: { context: api }\nservices:\n  api:\n    <<: *api\n";
    expect(composeBuilds(text, "compose.yaml")).toEqual({
      builds: [{ service: "api", context: "api", dockerfile: "api/Dockerfile" }],
      problems: [],
    });
  });

  it("names a file it cannot read, never guessing", () => {
    expect(composeBuilds("services: [unclosed\n", "compose.yaml")).toEqual({
      builds: [],
      problems: [expect.stringMatching(/^compose\.yaml is not valid YAML/)],
    });
    expect(composeBuilds("- a\n- b\n", "compose.yaml").problems).toEqual([
      "compose.yaml has no services mapping",
    ]);
    expect(composeBuilds("services:\n  a:\n    build: 3\n", "compose.yaml").problems).toEqual([
      "compose.yaml: service a's build is neither a path nor a mapping",
    ]);
    // a duplicate key is refused as Compose refuses it, found in one pass (review round 1)
    expect(
      composeBuilds("services:\n  a:\n    image: x\n  a:\n    image: y\n", "compose.yaml").problems,
    ).toEqual(['compose.yaml is not valid YAML (Map keys must be unique ("a"))']);
    // no services at all is a Compose file with nothing to build
    expect(composeBuilds("name: x\n", "compose.yaml")).toEqual({ builds: [], problems: [] });
  });
});

const RULE_REGISTER = new URL("./fixtures/rule-register/", import.meta.url);
const readJson = (rel: string): unknown => JSON.parse(readFileSync(new URL(rel, RULE_REGISTER), "utf8"));

describe("schemas", () => {
  it("knows the one vendored schema (exactly the files in schemas/) and it compiles", () => {
    expect([...SCHEMA_NAMES]).toEqual(
      readdirSync(new URL("../schemas/", import.meta.url)).map((f) => f.replace(/\.schema\.json$/, "")),
    );
    for (const name of SCHEMA_NAMES) expect(() => validateSchema(name, {})).not.toThrow();
  });

  it("example rule-register.json validates against rule-register", () => {
    const r = validateSchema("rule-register", readJson("example.json"));
    expect(r.issues).toEqual([]);
    expect(r.ok).toBe(true);
  });

  it("rule-register rejects at least two negative fixtures", () => {
    const cases = readdirSync(new URL("negative/", RULE_REGISTER));
    expect(cases.length).toBeGreaterThanOrEqual(2);
    for (const c of cases) {
      const { data } = readJson(`negative/${c}`) as { data: unknown };
      const r = validateSchema("rule-register", data);
      expect(r.ok, `rule-register/${c} should fail`).toBe(false);
      expect(r.issues.length).toBeGreaterThan(0);
      expect(r.issues[0]).toMatchObject({ rule: "schema" });
    }
  });

  it("rejects an unknown schema name", () => {
    expect(() => validateSchema("nope" as never, {})).toThrow(/unknown schema/);
  });
});
