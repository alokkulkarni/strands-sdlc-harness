---
name: conformance-register
description: Build a harness change's conformance and divergence register — one row per requirement and acceptance criterion with status, evidence, divergence and debt — through harness conformance build, and how conformance-accepted is satisfied on the PR. Use as the validator in phase 6.
---

# Conformance register

The register says, for every requirement and acceptance criterion of the frozen `requirements.md`,
whether the change meets it and, where it does not, how it differs and what debt is left. The validator
writes it on the phase 6 validator node; people accept any divergence on the change PR.

## Rows

Pipe a JSON array to `harness conformance build`, one object per requirement **and** per acceptance
criterion (`REQ-SEAT-001` and `REQ-SEAT-001/AC-1`, `REQ-SEAT-001/AC-2`, …):

```json
[
  { "requirement": "REQ-SEAT-001/AC-1", "status": "met",
    "evidence": ["web/src/SeatTrend.test.tsx::REQ-SEAT-001 AC-1 shows the 90-day trend"] },
  { "requirement": "REQ-SEAT-002/AC-1", "status": "deferred", "evidence": [],
    "divergence": "CSV export moved to the next change at the product owner's request.",
    "debt": { "type": "feature", "severity": "medium", "owner": "@product-owner", "due": "2026-12-15" } }
]
```

- `status`: `met`, `inspected`, `partial`, `diverged`, `deferred` or `dropped`.
- `evidence`: test IDs exactly as in `traceability.json` (`<file>::<test name>`), plus code locations or
  verdict paths if useful.
- **`met`** needs, for every criterion the row covers (all ACs for a requirement row), at least one cited
  test that **passes** in the current traceability, and no cited test that fails. Never write `met`
  without that proof.
- **`inspected`** is for a criterion no automated test can prove, verified by reading code or config. Its
  `evidence` is one inspection instead of a list:
  `{ "kind": "inspection", "cite": "api/src/main/resources/application.properties:L3-L6" }` — a committed file and
  its lines, which must exist at HEAD. The CLI adds `reviewer` (your run). It needs no divergence or debt, but the
  product owner accepts it on the change PR like a divergence, so never use it where a test could prove the row.
- **Anything else** needs `divergence` (what differs from the intent, requirements or plan, and why) and
  `debt` (`type`: tech, feature, test, doc or security; `severity`: critical, high, medium or low;
  `owner`; `due` as `YYYY-MM-DD`).
- **A divergence of the whole change** (a toolchain pin, a JDK newer than the release target, a browser not
  run), not of one requirement: a change-level row, `"requirement": "CHANGE/<slug>"` (lower-case words joined by
  hyphens, unique), `"status": "diverged"`, `"evidence": []`, with its divergence and debt. Write one per
  divergence, never a second row for a requirement. They appear in their own section of `conformance.md`, and
  the product owner accepts them on the PR like any other divergence.
- **A test project that cannot run** (a Playwright browser this environment cannot launch): a test passes
  only when it passes in every required project (`tests.requiredProjects`, by default every project it ran
  in), and `traceability.json` keeps each project's outcome in `projects`. When the person accepts leaving
  one out, write a change-level row for it — `"requirement": "CHANGE/firefox-not-run"`, `diverged`,
  `"projects": ["firefox"]`, its divergence and debt; `met` rows are then judged without that project. Only a
  change-level row names projects.

## Building and checking

As the validator (your allowlist has exactly these):

```bash
harness trace build --out --results api/target/surefire-reports --results web/test-results/e2e-junit.xml
harness conformance build <<'ROWS'
[ { "requirement": "REQ-SEAT-001/AC-1", "status": "met", "evidence": ["…"] }, … ]
ROWS
harness conformance verify
```

You have no file tools: pass the rows on stdin with a quoted heredoc as above (an apostrophe in the text needs no
escaping there). Leave out `--agent` and `--run-id`: the hooks record which run called the command, and that run is
the register's author (an `--agent` or `--run-id` you give must match that record; `--author` is a person's). A
refusal of rows that are not JSON names the position of the error. Build the register in the same run that records the validator verdict:
`harness conformance verify` checks the register is that run's, and `harness plan complete` refuses the validator
node without a current register. A refusal lists every refused row with its reason and, for a `met` row without a
passing result, the closest testcase in the attached test reports.

It writes `.harness/changes/<id>/conformance.json` and renders `docs/specs/<id>/conformance.md`. You do not
commit: the orchestrator commits them with the node's other records
(`git add .harness/changes/<id>/traceability.json .harness/changes/<id>/conformance.json
docs/specs/<id>/conformance.md`). Never edit `conformance.md` by hand — `verify` checks it is exactly the
rendering.

## Acceptance (`conformance-accepted`)

- Every row `met`: the gate passes with no review.
- Otherwise (any `inspected`, `partial`, `diverged`, `deferred` or `dropped` row) the change PR needs approving reviews of the **current** register (the review
  binds to the register's content, not its build time: building it again with the same rows, the same upstream — the same
  `traceability.json` — and the same reviewer on its inspected rows keeps it; any other change means a new review): lite — a product owner; regulated — a product owner and a tech lead,
  two different people, neither the requester. `harness gate verify` and `harness merge` check it.
