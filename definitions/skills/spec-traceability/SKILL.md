---
name: spec-traceability
description: Map a harness change's diff to its frozen requirements — how tests and code name REQ and AC IDs, running harness trace build with test results, and reading unmapped hunks as feature creep. Use when writing tests or code for a change, or when reviewing a PR delta.
---

# Spec traceability

`harness trace build` turns the frozen `requirements.md`, the test names and the diff into
`.harness/changes/<change-id>/traceability.json`: for each acceptance criterion, the tests that prove it,
their results, and the code that implements it. Anything the diff changes that names no requirement is
listed as an **unmapped hunk**.

## Naming tests

A test proves the criteria it names, in its own name or in the comment lines directly above it:

```ts
it("REQ-SEAT-001 AC-1 shows the 90-day trend", () => { … });

// REQ-SEAT-001 AC-2
it("shows an empty state", () => { … });
```

- Name the **acceptance criterion** (`REQ-…` then `AC-<n>`); a test naming only the requirement covers it
  only when the requirement has no ACs.
- Each `AC-<n>` pairs with the requirement named before it, so one test can prove criteria of two
  requirements: `REQ-A-001 AC-1 and REQ-B-002 AC-1 …`.
- Works for Java, Kotlin, JS/TS, Python, Go and Swift test declarations.

## Annotating code

Code maps through a `REQ-…` comment in the changed lines, or in the comment block right above the
declaration (function, method, class) that encloses the change. A requirement-level comment covers all
its ACs: `// REQ-SEAT-001` above `function seatTrend()`.

## Building it (the validator)

```bash
harness trace build --out --results reports/junit.xml   # JUnit report of the head, if you have one
harness trace build --out --results api/target/surefire-reports --results web/test-results/junit.xml  # several runners
```

- It reads tests and code from `HEAD`, so the change is committed before it runs (by its authors, or by the
  orchestrator before it dispatches the validator), and `harness evidence build` refuses a
  traceability built before code changed (only `.harness/` and `docs/` may change after it).
- `--results` records each test's pass/fail; a `met` row in the conformance register needs a passing one.
  Give one `--results` per report or report directory (Surefire writes one file per class); the runner is read
  from the report, or named as `--results playwright:<path>` (also `vitest:`, `surefire:`, `junit:`). Each case is
  read as the runner writes it: Vitest's file under its root and title after ` > `; Surefire's class under its
  module's `src/test/java/`, by the method a `@DisplayName` names or the display name itself; Playwright's file
  under its config's `testDir` and title after ` › `, once per project. Failing a name, the REQ/AC IDs in the
  reported name count when no other test of its file names the same ones. A template title — `it.each(…)('… %s …')`,
  `$name`, a template literal's `${…}` — matches by pattern: its placeholders any text but the runner's separator, the rest
  exactly; a case takes it only when no literal title matches and no other template title of its file does, and a
  file with a test titled by a name or an expression matches no template. Write the REQ/AC IDs
  in the title itself, not only in the table's values, so the test traces.
- A test run in Playwright projects keeps each project's outcome (`projects`); it passes when it passes in every
  project `tests.requiredProjects` names (default: every project it ran in); a failure in a project not required
  does not fail it. Other runs that disagree (the same test in two reports) count as a failure. Every disagreement
  is listed in a warning with the outcome counted, as are traced tests with no result and cases that matched no
  traced test (with the closest test): read them before you rely on the register.
- It prints the counts to report (`--json` `counts`): criteria by status and by result, traced tests with and
  without a result, every case of the reports as traced, untraced, unmatched or outside the change (by runner and
  by file), each project's outcomes and the unmapped hunks by class. Report those; never count by hand.

## The verdict's shape

Generated from the gate-verdict schema; `harness gate record` refuses anything else and names every problem at once:

- Top level: only verdict, reviewer, authors, reviewedCommit, summary and findings; the CLI fills the change, node, gate, time and hashes, and `reviewedCommit` with HEAD (leave it out: only a tests-red-first attestation names its red commit, and a person's approval the commit reviewed).
- `verdict`: pass, changes-required or fail.
- `reviewer`: `kind` (agent or tool; a person's approval is recorded with --human) and `id` (your agent id); no other key but session, modelAlias, model and reference.
- `findings`: a list; each has id, severity and message, and may have requirement, location and suggestion; `severity` is blocker, major, minor or info.
- `summary`: at most 1000 characters.

A minimal valid verdict on the validator's own node (an attestation; on an author's node `kind` is `agent`, a review); put your summary and findings in place of these:

<!-- verdict-example -->
```json
{
  "verdict": "pass",
  "reviewer": {
    "kind": "tool",
    "id": "validator"
  },
  "summary": "Every criterion has a passing test; no creep; one minor follow-up.",
  "findings": [
    {
      "id": "F-1",
      "severity": "minor",
      "message": "web/.nvmrc holds lts/*, which floats; the SDD pins a version.",
      "requirement": "NFR-002",
      "location": "web/.nvmrc:L1-L1",
      "suggestion": "Pin the LTS version the runs used."
    }
  ]
}
```

Record once, the real verdict: never a verdict to test the form (it is a real record on the node); if the line is refused, report the refusal as it is and stop. Pipe it on one line in single quotes: `printf '%s' '<the JSON>' | harness gate record --node <id> --gate validator`. Write an
apostrophe inside the JSON as `\u0027`, never `'` (a `'` ends the quoted JSON), or leave it out. A writer agent or a
person may give the verdict as a file in the checkout instead, named without "verdict" or "attestation"
(such as `.harness/tmp/<node>-record-input.json`; a file so named is a record's, which agents never write): `harness gate record --node <id> --gate validator --file <path>`
(a reviewer is read-only and pipes it).

## Reading unmapped hunks

Each unmapped hunk has a `location` and a `classification` (`creep`, `test-support`, `refactor` or
`generated`), sometimes with a `note`:

| What you see | Meaning | What to do |
|---|---|---|
| `creep`, location `file:Lx-Ly` | Changed code that names no requirement | Annotate it if it serves one; otherwise it is feature creep — remove it or raise it |
| `creep`, location `file:deleted Lx-Ly`, note "lines deleted" | Lines removed from code | Explain why (a removed check is a change too) |
| `creep`, location `file:deleted` / `file:binary` / `file:mode` / `file:empty` | A deleted, binary, permission-only or empty file | Explain it in the PR |
| `test-support` | Test helpers, edits inside test bodies (note "edits test …"), tests that name no requirement | Check a weakened assertion is not hiding here |
| `generated` | A file whose first line is a `GENERATED … do not edit` header | Regenerate instead of editing |
