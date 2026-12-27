---
name: model-risk
description: Model risk management — the register lifecycle (propose, evaluate, approve, register, monitor, review or retire), the register's governance fields, review dates (advisory in lite, blocking in regulated), re-approval of changed bindings with eval evidence, and the kill switch. Use as the platform team or when a change touches governance/models.yaml.
---

# Model risk (SDD 04, SDD 10 §4, REQ-GOV-007)

Agents name aliases (`harness/<alias>`); `governance/models.yaml` binds each alias to models per executor and
holds its governance: `approvedBy`, `approvedOn`, `evalScores` per role, `evaluatedOn`,
`dataClassifications`, `reviewBy`.

## Lifecycle

1. **Propose** — a PR to `governance/models.yaml` (a new alias, or a changed binding, role or data class).
2. **Evaluate** — the models policy check (the platform team's, against the base branch) lists the aliases that
   changed and the agents bound to them; run their eval suites (`tools/evals/run.sh`, `EVALS=1 tools/ci-local.sh`) and record the score for
   the alias's role and the run's date (`evaluatedOn`).
3. **Approve** — `approvedBy` and a later `approvedOn`; the score must reach the higher of the base's and the
   branch's `evalThreshold`. In the regulated profile the approver is not the PR's author: the models policy check,
   given the PR's number, reads the author from GitHub and refuses it.
4. **Register** — the PR merges; the gateway's configuration (`gateway-config`) is rendered from the register.
5. **Monitor** — gateway metrics (errors, cost, latency), gate failure rates per model, the critic's
   `changes-required` rate per author model.
6. **Review or retire** — before `reviewBy`. The register validation (CI step `model-register`) fails an
   alias past its review date in the regulated profile (and in a repository with no profile); in lite it is a
   warning. Retire with the kill switch (the alias disabled at the gateway), then rebind by PR.

## Rules that always block

The schema, Claude Code runs Claude models only (C-01), the cloud agent uses GitHub-hosted models (C-02), Bedrock
in approved EU regions only, compensating controls for traffic the gateway cannot see, and a binding for every
executor an agent lists. The regulated profile serves the governed register's backends only: starting the stack with
other backends is refused there.
