---
name: git-pr-lifecycle
description: Git and PR rules for a harness change — branches cut from the integration branch, semantic commits, opening the PR with gh, and merging only through harness merge per profile. Use as the orchestrator from branch to merge.
---

# Git and PR lifecycle

**A three-level change** (`"branching": "three-level"` in its plan, every greenfield change planned now) has node, phase and
change PRs instead of the one change PR below: `harness pr open` opens and readies each, a person approves each head,
and `harness merge --pr <n>` merges each; nothing is merged locally, no agent commits outside its own node's worktree
or pushes, and there is no draft PR at the freeze (the `p2-spec` phase PR carries the approval). The steps are in the
`task-dag` skill (**Three-level plans**) and the orchestrator's **Three-level changes**. The rest of this skill is the
earlier model's, for a plan without `branching`, and its commit rules hold for both.

## Branches

- `harness plan create` (or `harness feature start`, or `--from-intent`) cuts `feature/CHG-NNNN-<slug>`
  from the up-to-date integration branch (default `develop`), or from a `release/*` branch for a fix to a
  release candidate. Never from `main`.
- Never commit or push to `main`, the integration branch or `release/*`. Coders work in worktrees off
  the feature branch.

## Commits

`type(scope): summary` with type `feat`, `fix`, `test`, `docs`, `refactor`, `chore`, `build` or `ci`.
Failing tests (`test(…)`) come before the code that makes them pass (`feat(…)`). Build-node commits end
with a `Harness-Node: <node-id>` trailer (`implementation-plan` skill).

## The PR

1. `harness gate verify` passes locally.
2. The PR was opened as a draft at the spec freeze (`spec-freeze` skill). Write the body (the evidence summary
   from the `evidence-pack` skill, links to the frozen spec files) to a file in `.harness/tmp/` (git-ignored; never
   `/tmp` or a session scratchpad), update the PR and mark it ready; a plan with no freeze opens it here:

   ```bash
   gh pr edit <n> --body-file .harness/tmp/pr.md && gh pr ready <n>
   # no freeze: gh pr create --base develop --head feature/CHG-0001-… --title "feat: …" --body-file .harness/tmp/pr.md
   ```

3. `harness evidence build --pr <number>`.

## Merging — only through `harness merge`

`harness merge [--auto] [--pr <n>]` runs on the change's branch with a clean tree. It runs
`harness gate verify` first, then merges exactly the verified commit into the plan's base branch:

- a failed check refuses; a pending one needs `--auto`, which only a base whose branch protection requires that
  check accepts;
- a repository that runs no PR checks is refused with the ways out (a workflow on `pull_request`; in lite,
  `github.checks: none` on the base, a person's change); under `github.checks: none` plain `harness merge` merges at
  once;
- **lite**: merges now (or `--auto` as above); after the completion mark run it again once the checks cover that
  commit, with no new review;
- **regulated**: needs an approving review of the merged commit by a listed tech lead who is not the requester (after
  the completion mark, a new one of that commit), then always enables auto-merge.

Never run `gh pr merge` yourself.

## A workflow file

A PR that adds or changes a file under `.github/workflows/` (the delivery node's `ci.yml`) needs the `workflow` scope
on the person's own `gh` login to push and merge it: the orchestrator checks it with `gh auth status` before the delivery
node starts, and when GitHub refuses, `harness pr open` and `harness merge` name `gh auth refresh -s workflow`, which
the person runs. In a three-level change that is the delivery node's PR into `p5-build`, then the `p5-build` phase PR
and the change PR. The workflow runs on pull requests into the base, so the change PR waits for its check: GitHub
Actions must run in the repository (where it does not, that PR and every later one wait on a check that never
reports, until the person enables Actions). Never `gh auth status -t` or `gh auth token`.

## Nodes after the merge

Nodes that run after the merge (the release-manager's; in a plan laid out before docs ran before verify, the docs
nodes) run on `docs/<the change branch without feature/ or bugfix/>`, cut from the base. `harness merge` moves the
plan there right after a merge it makes; after an auto-merge, or for a change merged earlier, run
`harness merge --change <id>` on the base (a second run says it is already there). Run the nodes there, open their PR
into the base and merge it with `harness merge`: the merged nodes are never reviewed again.
