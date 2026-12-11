---
id: ADR-0018
title: Three-level branching — node, phase and change branches, each merged by PR after a person's approval
status: Proposed (D-48; Accepted at the HARNESS-SPEC-016 freeze; amended by D-51 at HARNESS-SPEC-019)
date: 2026-11-09
---

> **Carried from sdlc-harness** (commit `21adf8c`). Binding in this repository. Parts that depend on Claude Code, GitHub Copilot, plugins, devcontainers or hooks are superseded by ADR-0001, ADR-0005 and ADR-0006; `harness <command>` reads `sdlc <command>`. IDs in the text below — ADR numbers, decisions (`D-`), questions (`Q-`), constraints (`C-`), milestones — are sdlc-harness's: read them with the prefix `SH-`.


# ADR-0018 — Three-level branching: node, phase and change branches, each merged by PR after a person's approval

## Context
The owner (2026-11-09): "none of the harness agents followed the branching process correctly to create a branch work
on it and pr to approve to merge the branch. make sure it is.. branching strategy to be followed is the most important
part of agentic sdlc."

In the owner's testharness2 run (CHG-0001, lite) the change had one branch and one PR, open since the spec review.
Every node's work was done on Claude Code's local `worktree-agent-<id>` branches, never pushed and with no PR, and the
orchestrator merged them into the change branch itself after its gates (22 such merges, some inside other worktrees);
the lite profile then auto-merges the change PR. That is what SDD 02 §6 (D-26) and ADR-0011 allowed: writer nodes in
worktrees off the feature branch, merged back by the orchestrator, and auto-merge on green in lite.

Facts that bound the design (checked 2026-11-09):
- Claude Code makes a subagent's worktree itself (a `worktree-agent-*` branch from the default branch, or from `HEAD`
  with `worktree.baseRef: head`, which `harness run` sets); no setting names the branch or the directory. A
  `WorktreeCreate` hook replaces that: it prints the worktree's path, its failure stops the subagent's start, its
  input names only a generated slug (no agent, no node), and Claude Code never removes a worktree such a hook made
  (code.claude.com/docs/en/hooks, /worktrees, /sub-agents). The `Agent` call takes no working directory.
- Copilot CLI and IDE have no such hook; the Copilot cloud agent pushes `copilot/*` branches, opens draft PRs and
  takes a base branch at assignment (`base_ref` of the agent tasks API, `base_branch` of the issue assignment, both
  public preview; docs.github.com, use-cloud-agent-via-the-api).
- Verdicts name the reviewed commit, `tests-red-first` names the red commit, and a build node's commit window is
  read from its own commits (`plan-dag.ts` refuses a verdict whose commit is not an ancestor: a squash or cherry-pick
  breaks them).
- `harness merge` already binds an approval to the PR's head commit, and lite accepts the PR author's "Approved"
  Comment review because GitHub refuses an author's approval (owner decision 23).

## Decision
1. **Three levels, each a branch and a PR** (owner decision 117). A writer node — an agent node with an output outside
   `.harness/changes/<change-id>/` — works on its own node branch `<change branch>--<node-id>` with a PR into its
   phase branch; every phase with writer nodes has a phase branch `<change branch>--p<phase>-<name>` with a PR into
   the change branch; the change branch `feature/CHG-NNNN-<slug>` (or `feature/<KEY>-<slug>`, `bugfix/…`) has its PR
   into the base branch. `harness plan claim` cuts and pushes the phase and node branches and adds the node's
   worktree; nothing is merged locally.
2. **Every PR merges through `harness merge` after its gates and a person's approval of its head commit**, in every
   profile (owner decisions 118, 119): node PRs into the phase branch and phase PRs into the change branch with merge
   commits (so verdicts, red commits and commit windows keep naming the node's own commits), the change PR into the
   base squashed as before. No profile auto-merges. Verdicts are posted on the PR as a comment the CLI renders from
   the verdict files; no agent posts a status or check. A human gate whose subject is a phase's output — the spec
   freeze above all — is given on that phase's PR, so one review is both.
3. **Agents stay on their own branch** (owner decision 120). Hooks deny a harness agent's commit anywhere but the node
   branch of a running node whose agent it is, in that node's worktree (the orchestrator commits nothing with git), any push
   by an agent (the CLI pushes), and any merge, rebase or cherry-pick on a change or phase branch. The change's state
   (`.harness/changes/<change-id>/`) lives only on the change branch, as before, and only the CLI commits it. The
   control that needs no agent's cooperation is the `branching` check of `harness gate verify`, run by `harness merge`
   at every level and by the required check on the change PR: a change branch's first-parent commits may only be
   merges of approved phase PRs, merges of the base by `harness merge --base`, state-only commits and the CLI's own
   `plan create` and `freeze --supersede` commits; a phase branch's only merges of approved node PRs.
4. **Where agents run.** On Claude Code the `node-worktree` hook (`WorktreeCreate`) hands Claude Code the claimed
   node's prepared worktree on its node branch; because its input names no node, the orchestrator names the node with
   `harness plan worktree <node>` right before each dispatch of a writer node's agent (replacing a pending turn), and
   the hook hands out that node's worktree once and fails when none is named or the worktree is in use: the hook locks the worktree it hands out (`git worktree lock`, naming the agent), because Claude Code locks only the worktrees it makes itself, and a `SubagentStop` hook releases it (owner decision 135, D-51). On Copilot CLI and IDE a writer node runs in a
   session `harness run --node <id>` starts in its worktree. The cloud agent's `copilot/*` branch is its node branch,
   based on the phase branch.
5. **Changes already running finish as they began** (owner decision 121): `plan create` writes `branching:
   three-level` when asked (`--branching three-level`) until the orchestrator's method is built (M20e), then by default
   (owner decision 136, D-51); a plan without it keeps the earlier model.

## Consequences
- Each change has more PRs and more approvals: 17 for a two-stack greenfield change with a UX design node (10 node
  PRs, 6 phase PRs, 1 change PR; SDD 02 §6, clarifications log D-48), in about 14 sittings, because each phase
  boundary and each chain of nodes inside a phase waits for a person; only one phase's parallel node PRs batch. A fix
  after a later review adds a node and a phase PR, a re-freeze two approvals instead of one. `harness approvals list`
  and `harness plan status` list what waits.
- Every agent's work is pushed and reviewable on GitHub before it reaches a shared branch, and a review's authors are
  the agent runs on one node branch.
- ADR-0011's merge policy (auto-merge on green in lite) and ADR-0012's "merges [node PRs] into the change's feature
  branch" are amended for three-level changes: no auto-merge, and cloud-agent node PRs go into the phase branch. D-26,
  D-40 (G2, G4), D-44 (7), D-45 (1) and (3) and DEV-099's approval binding are amended as the clarifications log
  states. Changes planned before keep the earlier rules.
- Phase and change branches are not branch-protected on GitHub (the CLI pushes state commits to the change branch);
  the `branching` check is the control, as `harness gate verify` is for the gates.
- On Copilot CLI and IDE writer nodes run one at a time until a worktree mechanism exists there (residual).
- Claude Code never removes a worktree the hook made; `harness merge` removes the node's worktree after its PR merges.

## Alternatives considered
- **Two levels (node PRs straight into the change branch)** — fewer approvals; rejected by the owner's "a,b" (117), the
  integrator's reading of which is three levels (to be confirmed at review).
- **Hand out the only claimed node not yet handed out** — needs no extra command, but an author's second round after a
  review and a dispatch on resume find nothing to hand out.
- **Rename Claude Code's `worktree-agent-*` branch in the node's first step** (`harness plan start` run by the agent)
  — keeps Claude Code's own worktrees, but agents without Bash (requirements-analyst, spec-author, ux-designer,
  migration-planner) cannot run it, and it depends on the agent's first act.
- **Every writer node as its own headless session (`harness run --node`)** on Claude Code too — one mechanism for
  both CLIs, but writer nodes then run one at a time between orchestrator sessions.
- **State on `harness-state`** instead of the change branch — would let the change branch be PR-only, but moves every
  record the PR shows its reviewers away from the change; rejected to keep it simple.
