---
name: evidence-pack
description: Assemble a harness change's evidence pack — attaching scan reports, SBOMs and deploy records with harness evidence attach, building evidence.json before and after the PR, and the summary for the PR body. Use as the orchestrator or release manager (the security reviewer attaches its own reports).
---

# Evidence pack

`.harness/changes/<change-id>/evidence/evidence.json` gathers what the change proved: the spec freeze,
the nodes that ran and their executors, verdicts, human approvals, test results from the traceability,
scans, SBOM and versions. Nothing in it is made up; it is built from the change's own records.

## Attach reports

```bash
harness evidence attach --kind scan-report .harness/tmp/semgrep.sarif     # SARIF 2.1.0 (or Trivy JSON of a delivery image)
harness evidence attach --kind sbom sbom.cdx.json
harness evidence attach --kind deploy-record deploy-dev.json --description "dev deploy of the merge"
```

Kinds: `recipe-log`, `equivalence-diff`, `parallel-run-plan`, `scan-report`, `sbom`, `test-report`
(a node's red or green run: `--node <node-id>` names the copy `<node-id>.<file>`), `deploy-record`,
`other`. The file must be inside the repository; it is copied into `evidence/<kind>/`.

`evidence.json` also gets `tddCommits[]` (REQ-AGT-007): per acceptance criterion named in the test names,
the test node's red commit with its failing results and report, and the build node's green commit with its
passing results and report. A test whose name lists several criteria (`REQ-LIST-003 AC-1 AC-2`, `NFR-001 AC-1`)
counts for each; a requirement with no AC lines is named by its ID alone (`NFR-003 …`). A criterion with a red result but no green one is a warning of the build. A criterion another
stack's build node verifies again keeps the first pair (a note gives the count); two test nodes of the same build
node naming one criterion is a warning. Criteria the register records as `inspected` have no red/green and are
listed in one warning; any other criterion without an entry warns on its own.

## Build it

Building the pack is the orchestrator's; a release manager attaches its deploy record and reads the pack.

1. Before opening the PR, the validator's `traceability.json` must be current (built after the last code
   commit) and committed; then run `harness evidence build`.
2. Open the PR (see `git-pr-lifecycle`), then `harness evidence build --pr <number>` and commit the result.

A plan with a freeze node needs the freeze first. The regulated profile waits for the audit log (M04) and
`evidence-complete` (M13).

## PR summary

In the PR body: the change ID and requirement IDs, the freeze (files and approver), each requirement's
conformance status (from `conformance.md`), test counts, blocking scan findings (should be none) and links
to the frozen spec files and `evidence.json`.
