---
name: task-dag
description: Run a harness change's plan — the phases and nodes that creating and extending the plan produce, claiming and completing nodes, gates on each node, retries and worktrees. Use as the orchestrator to drive a change from Phase 0 to the PR.
---

# The task DAG

The plan is `.harness/changes/<change-id>/plan.json`. Never edit it by hand: every change goes through the
plan's own steps (creating, extending, claiming, completing, reopening), which validate it and commit it to the
change's branch. In this runtime `plan_status` shows the plan and the worker claims a node and prepares its worktree;
the other steps are not built yet: do your own part, report each (contract item 10).

## Shape

| Phase | Nodes (greenfield) | Gate on the node |
|---|---|---|
| 0 | `N01-clarify` (orchestrator) | `clarified` |
| 1 | `N02-requirements` (requirements-analyst) | `critic-verdict` |
| 2 | `N05-solution-arch` (drawio-architect, after `N02-requirements`), `N03-spec` (spec-author, after both), `N04-spec-freeze` (human gate) | `critic-verdict` (brownfield `solution-arch`: also `citations`), `spec-freeze-approval` |
| 3–8 | added by extending the plan after the freeze: UX design, failing tests, build (one coder per stack), diagrams (`docs-diagrams`, drawio-architect, `docs/knowledge/diagrams/`) then docs, verify (security, validator, critic) on all of it, PR and release | per agent |

The `solution-arch` node writes or amends the repository's solution architecture (`docs/architecture/solution.md`
and its views) before the spec, which follows it. It is numbered after the freeze node, so the other front nodes keep
their IDs, and creating the plan adds it only when the base is not a `release/*` branch, the template has a design
phase, `sdlc-design` is enabled and drawio-architect is in the squad's roster or the platform's shared teams (otherwise
it prints a notice with the fix; starting a feature and the intake decide it the same way). When the node finishes,
the document is stamped (the chain stamp) before the critic reviews it; once the review passes, it is rendered (PDF
and DOCX) and the files it writes committed in the evidence.

The `smoke` template keeps phases 0–2, 6 and 7 (no `solution-arch`); `docs-only` is brownfield B1–B5 with no freeze.

The delivery node (`N<k>-delivery`, release-manager, phase 5) comes after every build node when the frozen spec's
`delivery:` line names a component; its gates are `delivery-valid` (from the delivery check's report) and
`critic-verdict`, and the docs-diagrams node (or the docs node without one) and the phase-6 nodes depend on it. It writes the root `compose.yaml` and
the product's CI workflow (each component's `Dockerfile` is its build node's), fills its plan file first like a build
node, and runs only in Host mode, as does the security node of its plan (where Docker runs; never the runner image or
Actions). In a three-level plan it is one more node PR on `p5-build`. When its check fails on a component, that
component's build node is reopened by a person, with the cause as its reason (a conflict reopen while that node's PR
is merged into the open `p5-build`).

Only the release-manager's node runs after the merge (and the docs nodes of a plan laid out before they ran before
verify): those run on the change's `docs/…` branch (`git-pr-lifecycle` skill).

## The loop

1. `plan_status`: where the change is.
2. The plan's next ready nodes (their parents are complete).
3. The worker claims the node under its run.
4. Dispatch the node's agent in a fresh context; it reports its verdicts.
5. Completing the node refuses while any gate is missing or failing, or another run holds it.

Steps 2, 4 and 5 are not in this runtime yet (contract item 10).

- One agent or one human gate per node. Writer nodes run in their own worktree, which the worker prepares. In a plan
  without `"branching": "three-level"` (planned before node and phase branches) their branch is merged back once
  their gates pass; in a three-level plan nothing is merged locally (below).
- Completing with a failing verdict moves it to `verdicts/history/` and counts an attempt; after
  `maxAttempts` (3) the node is `blocked` — escalate to a tech lead.
- Human gates (`spec-freeze-approval`, `pr-approval`) are never claimed: the approval is recorded, then the node is
  completed.
- Validating the plan checks the rules (no cycles, every phase-3+ node behind the freeze, each node
  carries its agent's gates).
- Build nodes (phase 5) fill their plan file first: see the `implementation-plan` skill.

## Three-level plans: node, phase and change PRs

Every greenfield change planned now has `"branching": "three-level"` in its plan. A writer node (an agent node with an output
outside `.harness/changes/<change-id>/`) works on its own node branch with a PR into its phase branch; each phase with
writer nodes has a PR into the change branch; the change PR goes into the base. A person approves each PR's head and
the harness's merge merges it; nothing is merged locally, and agents never commit outside their own node's worktree
(`push` pushes only the run's own branch).

1. The worker claims the node: it cuts and pushes the phase and node branches and prepares its worktree, right before
   every dispatch of its agent.
2. The agent works and commits in that worktree.
3. Opening the node's PR commits its outputs with its `Harness-Node` line, stamps, pushes and opens its draft PR.
4. Its reviewers report their verdicts on that head.
5. Completing the node: `awaiting-merge` once its gates pass.
6. Marking its PR ready posts one verdicts comment; a person approves its head.
7. Merging it into the phase branch: the node is complete.
8. The phase's PR, once its last node PR merged; a person approves; it is merged.
9. The change PR as a draft, once the first phase PR merged.
10. The change PR marked ready once every node before the merge is complete and every phase merged; then a person's
    approval and the merge.

Steps 3–10 are not in this runtime yet (contract item 10).

- A human gate whose subject is a phase's output is given on that phase's PR (`spec-freeze-approval` on `p2-spec`) and
  recorded from that PR before it merges.
- `plan_status` lists the PRs waiting for a person (`waiting`). Stop once with all of them.
- Reopening a node sends an `awaiting-merge` node back to `running` after changes are requested or its PR
  conflicts; for a node whose PR merged, a new `-r<k>` round (or a conflict reopen while its phase PR is open).
- The Copilot executors are withdrawn (D-01): the worker runs every node.

## Budgets

The plan carries `budgetUsd` from `.harness/config.yaml` (`budgets.perPlanUsd`), and a node may carry its
own `budgetUsd`. Keep each dispatch within them and report spend with your progress updates; the
gateway's cost guard stops model calls at the budget once it exists (M06), leaving the plan
`paused-budget`.
