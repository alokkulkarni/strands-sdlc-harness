---
title: SDD 06 — Modernisation
status: Carried from sdlc-harness, where it was frozen; here a draft until the M02 freeze
---

> **Carried from sdlc-harness** (commit `21adf8c`). Binding here as adapted by `docs/requirements/carry-over.md` and `docs/sdd/SDD.md`. Parts that depend on Claude Code, GitHub Copilot, plugins, generated files or hooks are superseded by SDD §6–§9 and ADR-0001, ADR-0005, ADR-0006; `harness <command>` reads `sdlc <command>`. Links to diagrams and other files in the text point into sdlc-harness.


# SDD 06 — Modernisation

![Modernisation pipeline](../architecture/png/a09-modernisation.png)

## 1. Rule: migrate through intent, not line by line (ADR-0009)

Every migration follows one backbone:

1. **Reverse engineer** the source (SDD 05): graph, rules, screens.
2. **Characterise** current behaviour (section 3).
3. **Spec the target** from confirmed rules and contracts, language-neutral; freeze it.
4. **Build** through the normal pipeline (TDD with target-stack coders; characterisation
   tests are the acceptance bar).
5. **Prove equivalence** by differential testing, then parallel run or shadow traffic
   before cutover.

## 2. Strategy per component (migration-planner)

| Strategy | When | Typical work |
|----------|------|--------------|
| Retire | No callers, no business value | Remove after confirming with SME |
| Rehost | Platform move only | Containerise; no code change |
| Replatform | Runtime/framework upgrade | Version upgrade path (section 4) |
| Refactor | Structure is the problem | Incremental refactors behind tests |
| Rewrite | Language or architecture change | Spec-from-rules, new build |

Output: `migration-plan.md` (strategy, rationale, risk, order, dependencies) plus a
strangler-fig sequence: facade first, then components in dependency order, each with
its own cutover criteria. Critic and SME approve before any migration node runs.

## 3. Characterisation (characterisation-tester)

| Technique | Use for |
|-----------|---------|
| API record/replay | Services: record real request/response pairs in a test environment, replay against old and new |
| Approval / golden-master tests | Complex outputs (documents, reports, screens) |
| Batch snapshots | Batch jobs: input files → output files and DB state |
| Gherkin from confirmed rules | Business behaviour, runnable against both implementations |
| Property-based tests | Calculations with wide input ranges (rounding, limits) |

Suites live in the target repo under `tests/characterisation/` with adapters so the
same scenarios run against legacy and new. The suite must pass against legacy before
migration starts (REQ-MIG-002): gate `characterisation-green` on the B7 node (SDD 02 §8).

## 4. Version upgrades (upgrade-engineer)

Deterministic recipes first (REQ-MIG-004):

| Upgrade | Recipe tool |
|---------|-------------|
| Java 8/11/17 → 21, Spring Boot 2 → 3, `javax` → `jakarta` | OpenRewrite (Maven/Gradle plugin) |
| .NET Framework → .NET 8+ | .NET Upgrade Assistant |
| Angular versions | `ng update` |
| React / JS ecosystem | jscodeshift codemods, framework codemods |
| Android Gradle Plugin / Kotlin | AGP Upgrade Assistant, Gradle migration |
| Flutter / Dart | `dart fix --apply`, `flutter pub upgrade --major-versions` |

Then the agent loops: compile → test → fix, committing recipe output and manual fixes
separately so reviewers can tell them apart. The recipe log goes into evidence.

## 5. Legacy modernisation

Reader skills per source: `legacy-cobol-reader` (programs, copybooks, JCL, CICS maps,
DB2 SQL), `legacy-vb6-reader`, `legacy-dotnetfx-reader` (WebForms, WCF, Remoting),
`legacy-angularjs-reader`.

`numeric-semantics` skill and checks (REQ-MIG-005):
- COBOL `COMP-3` / packed decimal → exact decimal types (`BigDecimal`, `decimal`), never floats.
- Rounding modes (`ROUNDED`, truncation) reproduced explicitly and covered by property tests.
- EBCDIC collation and sort order differences called out where sorting or comparison matters.
- Fixed-width record layouts preserved at integration boundaries until consumers move.
- Batch → event/stream only as an explicit target-spec decision.

## 6. Cross-language

Java ↔ .NET, React Native → Flutter, Kotlin ↔ Swift and similar reuse the target-stack
coder agents (REQ-MIG-008). Inputs: target spec, confirmed rules, contracts, and for
UI work the reverse-engineered screen catalogue and Figma frames as the design reference.

## 7. Monolith to services

1. dependency-analyst computes module coupling and **data-access clusters** (which code
   reads/writes which tables) and proposes candidate bounded contexts with metrics.
2. drawio-architect draws the as-is and proposed to-be views.
3. critic challenges the boundaries (shared tables, chatty calls, transactional
   coupling); SME approves.
4. Extraction per service: strangler facade routes traffic; anti-corruption layer
   isolates the new model; data ownership moves separately from code (shared table →
   owned store via change data capture or dual-write with reconciliation, chosen per
   case in the target spec).

## 8. Equivalence and cutover

- **Differential testing**: same inputs to old and new, outputs diffed with documented
  tolerances (e.g. timestamps); report attached to evidence.
- **Parallel run / shadow traffic** plan approved before cutover (REQ-MIG-006): human gate
  `parallel-run-approval`; the plan is attached to evidence (`harness evidence attach --kind parallel-run-plan`).
- Cutover node requires `equivalence` + `parallel-run-approval`; the production cutover then needs
  `prod-release-approval` on the release, which is not a node in the change's plan (SDD 02 §6).
- Rollback path documented per component.
