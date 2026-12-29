---
name: characterisation-testing
description: Pinning legacy behaviour before a migration — the suite in tests/characterisation with one adapter interface (legacy now, target later), batch snapshots, Gherkin from confirmed rules tagged @rule:<id>, property tests for rounding and limits, record/replay and approval tests, canonical outputs for the equivalence diff, tolerances, the evidence run and the characterisation-green gate, and parallel-run plans. Use as characterisation-tester.
---

# Characterisation testing

The suite makes it impossible to change behaviour by accident. It runs against the legacy system before anything
changes (gate `characterisation-green` on B7) and against the target before cutover (`equivalence`).

## 1. Shape: one suite, one seam

The suite is a build-tool project in the target's language under `tests/characterisation/` (Maven for a Java
target: JUnit 5, Cucumber-JVM for the Gherkin). Every scenario talks to the system under test through one
interface, for example a batch:

```java
interface BatchAdapter { void run(Path input, Path output, Path work) throws Exception; }
```

- `LegacyAdapter` drives the legacy system: compile and run the legacy program (GnuCOBOL `cobc` in the runner
  image, every option explicit: `-std`, `-I` for copybooks), call its API in a test environment, or replay it.
- `TargetAdapter` drives the new code with the same contract (same input and output format). Before the target
  exists it fails — that is the red state the build node starts from.
- The adapter comes from `-Dcharacterisation.adapter=legacy|target`; refuse to run without it. Never branch on the
  adapter inside a scenario.
- Keep the integration boundary's format (fixed-width records stay fixed-width) until the target spec says
  otherwise (SDD 06 §5).

## 2. Techniques

| Technique | Use for | How |
|---|---|---|
| Batch snapshots | batch jobs | `snapshots/<case>/` input and expected output, both readable (decoded); expected recorded from legacy |
| Gherkin from confirmed rules | business behaviour | one scenario (or outline) per `sme-confirmed` rule, tagged `@rule:<id>`, steps behind the adapter |
| Property tests | rounding, limits, precision | seeded generator over the field's whole range plus the boundaries (exact half-cents, thresholds, the largest value the field holds, negatives); same seed on both sides |
| Record/replay | services | sanitised request/response pairs from a test environment, replayed against both |
| Approval / golden master | documents, reports, screens | the approved output file, compared exactly or with justified tolerances |

Decode numbers exactly (`numeric-semantics`): `COMP-3` to `BigDecimal` at the copybook's scale, never through a
float. Where the legacy behaviour surprises you (a value too large for its field silently losing digits, rounding
on an intermediate), pin it with a test and report it as a finding for the rules: the suite records what legacy
does, the SMEs decide what the target does.

## 3. Canonical outputs

Each case writes its output, decoded, to `${characterisation.out}/<case>.json` when the property is set: field
names from the copybook or contract, every value a string (decimals at their scale), no timestamps or generated
ids unless a tolerance covers them. The same case id on both sides (`snapshot-<dir>`, `scenario-<feature>-L<line>`,
`property-<name>`): the equivalence diff compares the legacy and target files of each case.

A tolerance is written down with its reason, never to hide a difference in a business value: `ignore` covers only
values without a digit (so keep timestamps and generated ids out of canonical outputs), and `abs` covers a decimal only
with a `rule` the SMEs confirmed that names the field. A behaviour the SMEs decided to change is an `accepted` entry in
`tests/characterisation/tolerances.json` — `{case, record, field, legacy, target, rule}`, the exact values — and the
rule lists the field in its `outputs` and records the decision in `numericSemantics` before the SMEs' review. Never
change an expected output to match the new system without SME approval. The equivalence diff is bound to the
commit both runs ran at: after any code change, run both again.

## 4. Running it for evidence

Commit the suite first (`test(characterisation): …`, with `commit` naming each path), then the evidence run on
legacy (the B7 node) follows. It runs `mvn … -f tests/characterisation/pom.xml test` with a fixed command, outside
the repository, without the runner's tokens, and stamps the Surefire reports, the Cucumber JSON and the outputs into
`.harness/changes/<id>/evidence/characterisation/<node>.legacy/` — the harness's files, never edit them. It passes
only when every test passed (none skipped, at least one) and every sme-confirmed rule has a passed `@rule:`
scenario; a tag naming no rule of the register fails it. The evidence run is not in this runtime yet: report it as
not run (contract item 10), and never stamp reports into `evidence/` yourself. Then report your attestation for the
`characterisation-green` gate (`reviewer.kind: tool`) as the last block of your final report; the gate check
re-checks the stamp. `mvn -f tests/characterisation/pom.xml test -Dcharacterisation.adapter=legacy` alone is for
writing and trying the suite; repository scripts (`./mvnw`) and compose files are not run.

## 5. Before cutover: the parallel-run plan

Write `docs/migration/parallel-run-plan.md`: scope (which component, which traffic or batches), duration, how
outputs are compared (the same canonical form and tolerances), exit criteria (zero unexplained differences over
the period), who watches, and the rollback. Attaching it to the evidence is not in this runtime yet: name its path
in your final report (contract item 10). The SMEs approve it (human gate `parallel-run-approval`) before the cutover
node can run.

The approval also binds `tests/characterisation/tolerances.json`: point the SMEs at it in the plan's PR, so they read
every `abs` bound (field, bound, reason, rule) and every `accepted` entry (case, record, field, both values, rule)
before they approve — changing either afterwards needs a new review. The equivalence report lists each bound beside
the number of values it covered.
