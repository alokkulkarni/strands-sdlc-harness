---
title: SDD 05 — Reverse engineering
status: Carried from sdlc-harness, where it was frozen; here a draft until the M02 freeze
---

> **Carried from sdlc-harness** (commit `21adf8c`). Binding here as adapted by `docs/requirements/carry-over.md` and `docs/sdd/SDD.md`. Parts that depend on Claude Code, GitHub Copilot, plugins, generated files or hooks are superseded by SDD §6–§9 and ADR-0001, ADR-0005, ADR-0006; `harness <command>` reads `sdlc <command>`. Links to diagrams and other files in the text point into sdlc-harness.


# SDD 05 — Reverse engineering

![Reverse engineering pipeline](../architecture/png/a08-reverse-engineering.png)

## 1. Principle: parse first, interpret second (ADR-0008)

Deterministic tools build the skeleton — symbols, calls, imports, dependencies, data
access, history. Agents name, group, explain and judge. Every generated statement
cites `file:line`, and the validator samples the citations (REQ-RE-007).

## 2. Pipeline

| Stage | Who | Output (in `.harness/re/`) |
|-------|-----|----------------------------|
| E1 Inventory | `harness re inventory` (deterministic) + repo-cartographer | `inventory.json`: languages, LOC, builds, modules, entry points, config, jobs, schemas, delivery files (below) |
| E2 Extract | `harness re extract` (parsers per language) | `graph.sqlite` (+ `graph.jsonl` export) |
| E3 History | `harness re history` | hotspots (churn × complexity), ownership, change coupling |
| E4 Module fan-out | repo-cartographer → one subagent per module (map) | `modules/<module>.json`: purpose, responsibilities, interfaces, citations |
| E5 System reduce | repo-cartographer | `system.json`: components, candidate bounded contexts |
| E6 Dependencies | dependency-analyst | `deps/{libraries,modules,services,data}.json` + diagrams |
| E7 Rules | rules-extractor | `rules/register.json`, `rules/*.dmn`, `rules/*.feature` |
| E8 UI | ui-reverse-engineer | `ui/screens.json`, screenshots, tokens, flows, Figma frames, HTML catalogue |
| E9 As-is docs | okf-documenter (`as-is` mode), drawio-architect | OKF bundle in `docs/knowledge/`, diagrams |
| E10 Verify | validator | `verdicts/<node>.citations.json`¹, `coverage.json` |

¹ Verdicts are per-change state (`.harness/changes/<change-id>/verdicts/`, SDD 02 §2), not
`.harness/re/`; only `coverage.json` is written to `.harness/re/`.

**Delivery files (D-57, REQ-RE-001).** `inventory.json` has a `delivery` section, found and parsed deterministically,
each entry citing `file:line`: every Dockerfile (`Dockerfile`, `Dockerfile.*`, `*.Dockerfile`, `Containerfile`) with the module whose
directory holds it (what it builds), its base images (`FROM`), exposed ports and whether it declares a `HEALTHCHECK`;
every Compose file (`compose.yaml`, `compose.yml`, `docker-compose.yaml`, `docker-compose.yml` and their
`.<name>.` overlays) with its services: build context (and so the Dockerfile and module) or image, ports,
`depends_on`, health check and profiles; every GitHub Actions workflow under `.github/workflows/` with its triggers,
jobs, the actions they use and the commands their `run` steps start; the harness's own workflows
(`harness-*.yml`, `copilot-setup-steps.yml`) listed by path only, marked as the harness's; and, by path only, another CI system's file (`.gitlab-ci.yml`,
`Jenkinsfile`, `.circleci/config.yml`, `azure-pipelines.yml`), not parsed. The delivery finder skips files under
`node_modules/` and `vendor/` (a rule of its own: the rest of the inventory lists what git lists). The same finder gives
`harness delivery verify` and the delivery node's default outputs their file set (SDD 02 §3), so a brownfield
change's delivery check covers the files already there. The `config` list keeps listing Dockerfiles and Compose
files as before.

## 3. Deterministic extractors

| Concern | Tools (pinned in runner image) |
|---------|-------------------------------|
| Parsing (all languages) | tree-sitter grammars: Java, C#, Kotlin, Swift, TypeScript/JavaScript, Dart, Python, Go, SQL, COBOL (community grammar); universal-ctags |
| Size and complexity | `scc` |
| Call graph / data flow | CodeQL CLI when licensed (Q-05); otherwise tree-sitter call resolution (best effort, marked lower confidence) |
| Java | `jdeps`, Maven `dependency:tree`, Gradle `dependencies`, annotation scan for Spring endpoints, JPA entities |
| .NET | `dotnet list package --include-transitive`, a small Roslyn analyser for symbols, EF Core models, ASP.NET routes |
| JS/TS | `dependency-cruiser`, `ts-morph` for symbols and React routes |
| Swift / Kotlin / Flutter | `swift package show-dependencies`, Gradle, `flutter pub deps`; manifests, nav graphs, storyboards, routes |
| COBOL | ProLeap COBOL parser (copybook expansion, JCL), data division layouts |
| SQL | `sqlglot` for embedded SQL and stored procedures → READS/WRITES edges |
| SBOM, licences, CVEs | Syft (CycloneDX), Snyk MCP (or Grype offline) |
| History | `git log --numstat` → churn, ownership, temporal coupling |

## 4. Code graph

Stored as SQLite (`graph.sqlite`) with an FTS index, exported to JSONL for diffing.

| Node types | Edge types |
|-----------|-----------|
| Repo, Module, File, Symbol (class, function, method), Endpoint, Client (outbound HTTP), Topic, Queue, Job, Table, Column, Screen, Component, Token, Rule, Test | CONTAINS, IMPORTS, CALLS, IMPLEMENTS, EXTENDS, DEPENDS_ON (library), EXPOSES, CALLS_REMOTE, PUBLISHES, CONSUMES, READS, WRITES, RENDERS, NAVIGATES_TO, USES_TOKEN, IMPLEMENTS_RULE, TESTED_BY |

Every node and edge carries `source: {file, startLine, endLine}` and
`confidence: high|medium|low` (high = parser-derived, low = inferred).

### `code-intel` MCP server tools

| Tool | Purpose |
|------|---------|
| `search_symbols(query, kind?)` | Find symbols by name/text |
| `get_symbol(id)` | Definition with source span |
| `callers(id, depth)` / `callees(id, depth)` | Call graph walk |
| `dependents(module)` / `dependencies(module)` | Module graph |
| `data_access(table)` | Code that reads/writes a table |
| `endpoints(filter?)` / `remote_calls(filter?)` | API surface and outbound calls |
| `screens()` / `screen(id)` | UI inventory |
| `rules(filter?)` / `rule(id)` | Business rule register |
| `hotspots(top)` | Change hotspots |
| `cite(file, start, end)` | Return exact source text for a citation (used by the validator) |

The server is read-only and serves the graph of the repo it is started in (or the
workspace manifest's repos).

## 5. Scale

- Map-reduce: the cartographer fans out one subagent per module (bounded by plan
  concurrency) and writes module summaries to files; a reduce step builds the system view.
- Bulk summarisation can use `model-tasks` with a cheap approved model (SDD 04).
- Incremental: `harness re update --since <sha>` re-extracts changed files, re-runs only
  affected modules and rules, and diffs the graph. A nightly workflow keeps as-is docs
  current (REQ-RE-008).

## 6. Business rules

Pipeline:
1. **Candidates** — static analysis finds rule sites: branches on domain fields,
   validations, calculations, constants and magic numbers, state transitions, SQL
   predicates, stored procedures, rules-engine artefacts (Drools, Pega, DMN).
2. **Slice** — the code that influences each candidate is isolated (graph walk).
3. **Interpret** — rules-extractor writes the rule in structured form
   (schema: [`rule-register.schema.json`](../../packages/core/schemas/rule-register.schema.json)):
   `id`, `name`, `domain`, `condition`, `action`, `inputs`, `outputs`, `sources[]`,
   `confidence`, `status`, `examples[]`.
4. **Deduplicate** — rules with the same intent in several places are grouped; any
   difference between them is raised as an **inconsistency finding**.
5. **Review** — status moves `extracted → reviewed` (critic) → `sme-confirmed` (human,
   via PR review on the register). Only confirmed rules feed migration specs.

Outputs: one OKF concept per rule (linked to components, tables, screens, tests),
decision tables (DMN 1.4 where a rules engine is in play, Markdown tables otherwise),
and Gherkin scenarios that become executable characterisation tests (SDD 06).

## 7. UI reverse engineering

1. **Static inventory** — routes and screens from React/Angular routers, Android nav
   graphs and activities, iOS storyboards and SwiftUI views, Flutter routes, Razor/JSP
   pages; components and their props; design tokens from theme/CSS files.
2. **Dynamic capture** — the app runs in the Docker stack with seeded test data:
   Playwright walks web routes; Maestro / emulator (Android) and simulator on macOS
   host (iOS) walk mobile screens. Each screen yields a screenshot, accessibility tree
   and the API calls observed.
3. **Outputs (D-08):**
   - **Figma frames** — per screen, rebuilt with tokens as Figma variables (Figma MCP write).
   - **draw.io diagrams** — screen-flow, navigation map, user journeys.
   - **Interactive HTML catalogue** — screens, components, APIs called, business rules
     behind each screen; published as an artifact and served by the `okf-viewer`
     container.

## 8. As-is documentation

okf-documenter in `as-is` mode produces: system overview, component catalogue, API
catalogue (OpenAPI generated from code), data dictionary and ERD, key-flow sequence
diagrams, reconstructed decisions ("inferred ADRs", marked as inferred), onboarding
guide — all as OKF concepts (SDD 07).

## 9. Trust and coverage

- Citation format: `path/to/file.ext:L120-L148`.
- The validator samples 20% of citations (configurable) via `code-intel.cite` and fails
  the gate if any sampled citation does not support its statement.
- `coverage.json`: % files/LOC referenced by docs; % rules `sme-confirmed`; % behaviour
  covered by characterisation tests; % screens captured.
- Untrusted content (REQ-RE-010): code, comments and data are wrapped as data in agent
  inputs; instructions found in them are reported as findings and never executed.
