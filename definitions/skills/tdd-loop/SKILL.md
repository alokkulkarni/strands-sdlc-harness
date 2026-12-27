---
name: tdd-loop
description: The red, green, refactor loop as the harness checks it — failing tests committed first, the commit order and trailers, narrow test runs, and what never to do to get green. Use as a stack coder or QA engineer on a build node.
---

# TDD loop

Build nodes are checked for test-first order. Before the first commit, fill the node's plan file
(`plan/<node-id>.md`, `implementation-plan`): completing the node refuses a node without it. The
`tests-red-first` gate names the red commit (`reviewedCommit`: in this branch, not in the base branch) and
reads the node's test report from `.harness/changes/<change-id>/evidence/test-report/<node-id>.*`.
The red run's report (JUnit XML, or TRX from `dotnet test`) is attached under your node (several files at once
for one-report-per-class tools); never write the evidence folder by hand. A coder's green run's report is
attached the same way under its own build node: the evidence build pairs them into `tddCommits[]`, the
red commit with its failing results and the green commit with its passing ones, per acceptance criterion
(REQ-AGT-007) — which it reads from the test names, so name every test with its requirement and criterion.
Attaching in a node worktree records each file on its own, so parallel nodes merge back cleanly.
An attached copy is never overwritten by accident: a later round's report of the same node (after a review asked for
changes) replaces the earlier copy, named `<node-id>.<earlier file>` (the new report may have the same name), so
the gates and the evidence read only the newest; the earlier copy moves to `evidence/history/` for the record.
Attaching is not in this runtime yet: name each report file in your final report (and, for a later round, the
earlier copy it replaces) (contract item 10).

## Loop

1. **Red.** Write tests for the node's acceptance criteria, named with their requirement IDs
   (`REQ-HLT-001 AC-1 returns 200 and ok`). Run them and see them fail for the right reason. Commit:
   `test(<scope>): <what the tests pin>`. In a new module, with no
   build file yet, the tests node writes the minimal build file the run needs with its tests, and failing stubs
   (every body throws "not implemented", no logic) of the types its tests name in the code directory; the build
   node extends that same build file (what the production code needs), never replaces it, and replaces the stubs.
2. **Green.** Write the least code that passes them. Run the narrow set (the changed test files) until
   green, then the module's suite. Commit: `feat(<scope>): …` or `fix(<scope>): …`.
3. **Refactor.** Improve names and structure with the tests green; commit `refactor(<scope>): …`.

Repeat per acceptance criterion or small group; keep each commit building.

Commit with the `commit` tool, naming each path you wrote (never one you did not) and the message, for example
`test(<scope>): <what the tests pin>`. The worker ends the message with your node's `Harness-Node: <node-id>` line,
so leave it out of yours: the tool refuses a message that holds one.

## Narrow runs

Run only what changed while iterating (one test file, one test name), then the package's full suite
before each commit, and the repository's suite before the node completes.

## Never

- Weaken, skip, delete or rewrite a failing test to get green. If a test is wrong, say why in the node's
  plan file (Departures) and let the critic decide.
- Commit implementation before its tests, or squash red and green into one commit.
- Mock the unit under test, or assert on implementation details the requirement does not name.
