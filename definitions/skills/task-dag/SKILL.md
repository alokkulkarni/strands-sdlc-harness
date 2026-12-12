---
name: task-dag
description: Run a harness change's plan — the phases and nodes harness plan create and extend produce, claiming and completing nodes, gates on each node, retries and worktrees. Use as the orchestrator to drive a change from Phase 0 to the PR.
---

# The task DAG

The plan is `.harness/changes/<change-id>/plan.json`. Never edit it by hand: every change goes through the
`harness plan` commands, which validate it and commit it to the change's branch.

## Shape

| Phase | Nodes (greenfield) | Gate on the node |
|---|---|---|
| 0 | `N01-clarify` (orchestrator) | `clarified` |
| 1 | `N02-requirements` (requirements-analyst) | `critic-verdict` |
| 2 | `N05-solution-arch` (drawio-architect, after `N02-requirements`), `N03-spec` (spec-author, after both), `N04-spec-freeze` (human gate) | `critic-verdict` (brownfield `solution-arch`: also `citations`), `spec-freeze-approval` |
| 3–8 | added by `harness plan extend` after the freeze: UX design, failing tests, build (one coder per stack), diagrams (`docs-diagrams`, drawio-architect, `docs/knowledge/diagrams/`) then docs, verify (security, validator, critic) on all of it, PR and release | per agent |

The `solution-arch` node writes or amends the repository's solution architecture (`docs/architecture/solution.md`
and its views) before the spec, which follows it. It is numbered after the freeze node, so the other front nodes keep
their IDs, and plan create adds it only when the base is not a `release/*` branch, the template has a design phase,
`sdlc-design` is enabled and drawio-architect is in the squad's roster or the platform's shared teams (otherwise the command prints a notice with the
fix; `feature start` and `feature intake` decide it the same way). When the node finishes, stamp the document
(`harness chain stamp docs/architecture/solution.md`) before the critic reviews it; once the review passes, render it
(`harness docs render docs/architecture/solution.md --pdf --docx`) and commit the files it writes in the evidence.

`--template smoke` keeps phases 0–2, 6 and 7 (no `solution-arch`); `docs-only` is brownfield B1–B5 with no freeze.

The delivery node (`N<k>-delivery`, release-manager, phase 5) comes after every build node when the frozen spec's
`delivery:` line names a component; its gates are `delivery-valid` (from `harness delivery verify`'s report) and
`critic-verdict`, and the docs-diagrams node (or the docs node without one) and the phase-6 nodes depend on it. It writes the root `compose.yaml` and
the product's CI workflow (each component's `Dockerfile` is its build node's), fills its plan file first like a build
node, and runs only in Host mode, as does the security node of its plan (where Docker runs; never the runner image,
Actions or the Copilot cloud agent). In a three-level plan it is one more node PR on `p5-build`. When its check fails
on a component, that component's build node is reopened by a person: `harness plan reopen <build node> --reason
"<cause>"`, or with `--conflict` while that node's PR is merged into the open `p5-build`.

Only the release-manager's node runs after the merge (and the docs nodes of a plan laid out before they ran before
verify): those run on the change's `docs/…` branch (`git-pr-lifecycle` skill).

## The loop

```bash
harness plan status            # where the change is
harness plan next              # nodes ready to run (their parents are complete)
harness plan claim <node> --run-id <id> --executor claude-code
# … dispatch the node's agent in a fresh context; it records its verdicts …
harness plan complete <node> --run-id <id>   # refuses while any gate is missing or failing, or another run holds it
```

- One agent or one human gate per node. Writer nodes run in a `git worktree` (`isolation: worktree`). In a plan
  without `"branching": "three-level"` (planned before node and phase branches) merge their branch back once their
  gates pass; in a three-level plan nothing is merged locally (below).
- `plan complete` with a failing verdict moves it to `verdicts/history/` and counts an attempt; after
  `maxAttempts` (3) the node is `blocked` — escalate to a tech lead.
- Human gates (`spec-freeze-approval`, `pr-approval`) are never claimed: record the approval, then
  `harness plan complete` the node.
- `harness plan validate` checks the rules (no cycles, every phase-3+ node behind the freeze, each node
  carries its agent's gates).
- Build nodes (phase 5) fill their plan file first: see the `implementation-plan` skill.

## Three-level plans: node, phase and change PRs

Every greenfield change planned now has `"branching": "three-level"` in its plan. A writer node (an agent node with an output
outside `.harness/changes/<change-id>/`) works on its own node branch with a PR into its phase branch; each phase with
writer nodes has a PR into the change branch; the change PR goes into the base. A person approves each PR's head and
`harness merge --pr <n>` merges it; nothing is merged locally, and agents never commit outside their own node's
worktree or push.

```bash
harness plan claim <node> --run-id <run>       # cuts and pushes the phase and node branches, adds .harness/worktrees/<node>/
harness plan worktree <node>                   # right before every dispatch of its agent (isolation: worktree)
# … the agent works and commits in that worktree …
harness pr open --node <node> --run-id <run>   # commits its outputs with its Harness-Node line, stamps, pushes, opens its draft PR
# … its reviewers record their verdicts on that head …
harness plan complete <node> --run-id <run>    # awaiting-merge once its gates pass
harness pr open --node <node> --ready          # one verdicts comment, PR ready; a person approves its head
harness merge --pr <n>                         # merged into the phase branch; the node is complete
harness pr open --phase <p>                    # once the phase's last node PR merged; a person approves; harness merge --pr <n>
harness pr open --change                       # the change PR as a draft, once the first phase PR merged
harness pr open --change --ready               # every node before the merge complete, every phase merged; then approval and harness merge --pr <n>
```

- A human gate whose subject is a phase's output is given on that phase's PR (`spec-freeze-approval` on `p2-spec`) and
  recorded with `harness gate record --node <gate node> --gate <gate> --human --pr <phase PR>` before it merges.
- `harness plan status` lists the PRs waiting for a person, with the command for each. Stop once with all of them.
- `harness plan reopen <node>` sends an `awaiting-merge` node back to `running` after changes are requested or its PR
  conflicts; for a node whose PR merged, a new `-r<k>` round (or `--conflict` while its phase PR is open).
- On Copilot CLI `harness run` runs ready writer nodes in their worktrees between orchestrator sessions; in Copilot in
  the IDE a person runs each with `harness run --node <node> --executor copilot-cli`. A Copilot cloud agent node's PR
  is its own, from a `copilot/*` branch into the phase branch: it has no worktree and no `harness pr open --node`
  before `--ready`.

## Budgets

The plan carries `budgetUsd` from `.harness/config.yaml` (`budgets.perPlanUsd`), and a node may carry its
own `budgetUsd`. Keep each dispatch within them and report spend with your progress updates; the
gateway's cost guard stops model calls at the budget once it exists (M06), leaving the plan
`paused-budget`.
