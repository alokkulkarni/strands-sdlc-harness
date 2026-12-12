---
name: tdd-loop
description: The red, green, refactor loop as the harness checks it — failing tests committed first, the commit order and trailers, narrow test runs, and what never to do to get green. Use as a stack coder or QA engineer on a build node.
---

# TDD loop

Build nodes are checked for test-first order. Before the first commit, fill the node's plan file
(`plan/<node-id>.md`, `implementation-plan`): `harness plan complete` refuses a node without it. The
`tests-red-first` gate names the red commit (`reviewedCommit`: in this branch, not in the base branch) and
reads the node's test report from `.harness/changes/<change-id>/evidence/test-report/<node-id>.*`.
Attach the red run's report (JUnit XML, or TRX from `dotnet test`) under your node with
`harness evidence attach --kind test-report --node <node-id> <report>…` (several files at once for
one-report-per-class tools); never write the evidence folder by hand. A coder attaches its green run's
report the same way under its own build node: `harness evidence build` pairs them into `tddCommits[]`, the
red commit with its failing results and the green commit with its passing ones, per acceptance criterion
(REQ-AGT-007) — which it reads from the test names, so name every test with its requirement and criterion.
Attaching in a node worktree records each file on its own, so parallel nodes merge back cleanly.
An attached copy is never overwritten by accident: a later round's report of the same node (after a review asked for
changes) is attached with `--replaces`, naming the earlier copy (the new report may have the same name) —
`harness evidence attach --kind test-report --node <node-id> --replaces <node-id>.<earlier file> <new report>` — so
the gates and the evidence read only the newest; the earlier copy moves to `evidence/history/` for the record.

## Loop

1. **Red.** Write tests for the node's acceptance criteria, named with their requirement IDs
   (`REQ-HLT-001 AC-1 returns 200 and ok`). Run them and see them fail for the right reason. Commit:
   `test(<scope>): <what the tests pin>` with the `Harness-Node: <node-id>` trailer. In a new module, with no
   build file yet, the tests node writes the minimal build file the run needs with its tests, and failing stubs
   (every body throws "not implemented", no logic) of the types its tests name in the code directory; the build
   node extends that same build file (what the production code needs), never replaces it, and replaces the stubs.
2. **Green.** Write the least code that passes them. Run the narrow set (the changed test files) until
   green, then the module's suite. Commit: `feat(<scope>): …` or `fix(<scope>): …` with the trailer.
3. **Refactor.** Improve names and structure with the tests green; commit `refactor(<scope>): …`.

Repeat per acceptance criterion or small group; keep each commit building.

Write each message out with `-m`, one `-m` per paragraph, the trailer the last:
`git commit -m "test(<scope>): <what the tests pin>" -m "Harness-Node: <node-id>"`. The hooks refuse a message the
shell computes (`-m "$(cat <<'EOF' …)"`, a heredoc, a variable) or an editor; `-F <a file in your worktree>` holding
the same text also works.

## Narrow runs

Run only what changed while iterating (one test file, one test name), then the package's full suite
before each commit, and the repository's suite before the node completes.

## Never

- Weaken, skip, delete or rewrite a failing test to get green. If a test is wrong, say why in the node's
  plan file (Departures) and let the critic decide.
- Commit implementation before its tests, or squash red and green into one commit.
- Mock the unit under test, or assert on implementation details the requirement does not name.
