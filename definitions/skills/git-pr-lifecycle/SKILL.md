---
name: git-pr-lifecycle
description: Git and PR rules for a harness change — branches cut from the integration branch, semantic commits, opening the PR, and merging only through the harness's merge per profile. Use as the orchestrator from branch to merge.
---

# Git and PR lifecycle

**A three-level change** (`"branching": "three-level"` in its plan, every greenfield change planned now) has node, phase and
change PRs instead of the one change PR below: the harness opens and readies each, a person approves each head, and
the harness's merge merges each; nothing is merged locally, no agent commits outside its own node's worktree (`push`
pushes only the run's own branch), and there is no draft PR at the freeze (the `p2-spec` phase PR carries the
approval). The steps are in the `task-dag` skill (**Three-level plans**) and the orchestrator's **Three-level
changes**. The rest of this skill is the earlier model's, for a plan without `branching`, and its commit rules hold
for both. Opening, updating, readying and merging a PR are not in this runtime yet: do your own part and report each
(contract item 10).

## Branches

- Creating the plan (or starting the feature, or from an intent) cuts `feature/CHG-NNNN-<slug>`
  from the up-to-date integration branch (default `develop`), or from a `release/*` branch for a fix to a
  release candidate. Never from `main`.
- Never commit or push to `main`, the integration branch or `release/*`. Coders work in worktrees off
  the feature branch.

## Commits

`type(scope): summary` with type `feat`, `fix`, `test`, `docs`, `refactor`, `chore`, `build` or `ci`.
Failing tests (`test(…)`) come before the code that makes them pass (`feat(…)`). Every node commit ends
with a `Harness-Node: <node-id>` trailer, which the worker writes (`implementation-plan` skill).

## The PR

1. The gate check passes.
2. The PR was opened as a draft at the spec freeze (`spec-freeze` skill). Its body (the evidence summary
   from the `evidence-pack` skill, links to the frozen spec files) goes in when it is updated and marked ready; a
   plan with no freeze opens it here (base the integration branch, head the feature branch, a `feat: …` title). Put
   the body in your final report; never write it to a file outside your outputs.
3. The evidence build runs with the PR's number.

## Merging — only through the harness's merge

The merge runs on the change's branch with a clean tree. It runs the gate check first, then merges exactly the
verified commit into the plan's base branch:

- a failed or pending check refuses; nothing is auto-merged (REQ-GOV-005);
- every merge needs a listed approver's approving review of the merged commit, in every profile (regulated: a
  tech lead; never the requester's in regulated or without GitHub's enforcement); after the completion mark, a new
  one of that commit;
- a repository that runs no PR checks is refused with the ways out (a workflow on `pull_request`; in lite,
  `github.checks: none` on the base, a person's change); under `github.checks: none` the merge needs no check, and
  still the approval.

Never merge a PR on GitHub yourself.

## A workflow file

A PR that adds or changes a file under `.github/workflows/` (the delivery node's `ci.yml`) needs the `workflow` scope
on GitHub to push and merge it. No credential is in an agent's sandbox to check it (withdrawn): when GitHub refuses a
push or a merge for the scope, report the refusal as it is and stop, so a person grants it. In a three-level change
that is the delivery node's PR into `p5-build`, then the `p5-build` phase PR and the change PR. The workflow runs on
pull requests into the base, so the change PR waits for its check: GitHub Actions must run in the repository (where
it does not, that PR and every later one wait on a check that never reports, until the person enables Actions). Never
handle or ask for a token.

## Nodes after the merge

Nodes that run after the merge (the release-manager's; in a plan laid out before docs ran before verify, the docs
nodes) run on `docs/<the change branch without feature/ or bugfix/>`, cut from the base. The merge moves the
plan there right after a merge it makes; for a change merged earlier, the merge is recorded on the base (a second
run says it is already there). Run the nodes there, open their PR into the base and merge it through the harness's
merge: the merged nodes are never reviewed again.
