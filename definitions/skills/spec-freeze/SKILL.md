---
name: spec-freeze
description: Write the SDD for a harness change and freeze the spec — critic review, the human approval bound to the reviewed commit, harness freeze, and re-freezing after a change. Use as the spec author or orchestrator in phases 1 and 2.
---

# Spec freeze

After the freeze, the change is built against exactly the files that were reviewed and approved; any
later edit to them fails `spec-integrity` until it is re-reviewed and re-frozen.

## What gets frozen

`docs/specs/<change-id>/requirements.md`, `sdd.md`, `intent.md` (when the change came from an intent),
`contracts/` and `adr/`. Never `plan.md`, `plan/`, `conformance.md` or phase 3's `design/` — they are written after
the freeze. Put nothing else in that folder before the freeze: unknown files, and `design/` before a first freeze,
are refused.

**The solution architecture is approved, not frozen.** In a plan with a `solution-arch` node, the repository's
`docs/architecture/` (the solution architecture and its views) is written before the spec, and the one freeze approval
covers requirements, architecture and spec. `harness freeze` refuses while anything under `docs/architecture/` is
uncommitted, or changed after the approval's reviewed commit, the `solution-arch` review or the spec's review. After
the freeze, a commit of this change that changes `docs/architecture/` (other than a clean merge of the base) fails
`harness gate verify` until the change is re-frozen (a new approval, then `harness freeze --supersede`).

## SDD (`sdd.md`)

Keep it short and concrete: context and goals (linking the requirement IDs), the design (components,
data, interfaces), decisions with their reasons (an ADR in `adr/`, one decision per file, for anything
hard to reverse), risks, and how each requirement will be verified.

**Contracts** go in `contracts/`: one file per interface in its standard format (OpenAPI for HTTP APIs,
AsyncAPI for events), versioned in the file name (`contracts/payments-v2.yaml`). The SDD links to them
instead of repeating them; consumers and the conformance register cite them.

## The procedure

The authors write; every command below is the orchestrator's unless a step names another actor (the critic records its
own verdict; the approvers review on GitHub). The spec author has no Bash.

1. The authors finish `requirements.md` and `sdd.md`; the orchestrator stamps and commits each (the authors have no
   `git commit`). In a three-level change `harness pr open --node` does both (below). In a plan with a `solution-arch` node, the
   SDD, contracts and ADRs follow `docs/architecture/solution.md`: they add no container, integration, store,
   deployment element, security boundary or observability element the document does not show, and each
   non-distributed choice the document marks has its ADR in `adr/`.
2. The `critic` reviews them in a fresh context and records `critic-verdict` on the spec node
   (`harness gate record --node <spec node> --gate critic-verdict`, `N03-spec` in greenfield plans; see
   `harness plan status`); fix findings and repeat (three rounds at most).
3. (A three-level change: below, **In a three-level change**.) Complete the requirements and spec nodes (`harness
   plan complete <node>`, which commits and pushes the plan): an approval counts only when the commit it reviewed has the freeze node waiting (its parents complete),
   and one review counts for one gate only (DEV-099). Then open the change's PR as a draft against the base branch (`gh pr create --draft --body-file`, linking
   the spec files) and ask the approvers (the squad's product owners or tech leads; in the regulated
   profile not the requester) to approve it; in a headless run, stop with its link. Record only their
   review on that PR, never a reply in the session, the PR's merge or a comment. In lite, when the
   approver authored the PR, GitHub refuses their approval: a Comment review whose
   first line is just "Approved" counts (or "Approved." or "Approved!"; anything more on the next line:
   `gh pr review <n> --comment --body "Approved"`). Record it with the PR's number; the CLI reads the
   review's URL, approver and commit itself and refuses when there is no such review (never `gh api`, never decode review ids):

   ```bash
   harness gate record --node <freeze node> --gate spec-freeze-approval --human --pr <n>
   ```

4. `harness freeze` hashes the files into `.harness/changes/<id>/spec-freeze.json`. It refuses when the
   approval or the critic review is older than the last spec commit, so approve the final text.
5. `harness plan complete <freeze node>`, then `harness plan extend --root <stack>=<dir> …` (one `--root` per stack
   the change builds, the directories of the frozen spec's module layout) adds the later phases.

## In a three-level change

Every greenfield change planned now has `"branching": "three-level"` in its plan; there the procedure above runs through node and
phase PRs, and nothing is merged locally:

1. Each author works in its node's worktree (`harness plan worktree <node>` right before the dispatch). `harness pr
   open --node <node> --run-id <run>` stamps and commits its file on its node branch (not the orchestrator by hand)
   and opens its PR into the phase branch; the critic reviews that head; once it passes, `harness plan complete`,
   `harness pr open --node <node> --ready`, a person's approval and `harness merge --pr <n>`.
2. The requirements reach the change branch through the `p1-requirements` phase PR, the solution architecture and
   the spec through the `p2-spec` phase PR (`harness pr open --phase 2`, once both node PRs merged). There is no draft
   change PR for the freeze: the approvers' approving review of the `p2-spec` PR's head is `spec-freeze-approval` and
   the phase PR's approval at once (in lite, as the PR's author, `gh pr review <n> --comment --body "Approved"`).
3. Record it from that PR (`harness gate record --node <freeze node> --gate spec-freeze-approval --human --pr <the
   p2-spec PR>`), `harness merge --pr <the p2-spec PR>`, then `harness freeze`, `harness plan complete <freeze node>`
   and `harness plan extend --root <stack>=<dir> …`.
4. **A re-freeze** goes through its own node and phase PRs: `harness plan reopen <spec node> --refreeze` cuts
   `<change branch>--p2-spec-s<n>` and `<change branch>--<spec node>-s<n>` and adds the worktree (the spec node stays
   complete); each author writes its part of the draft there in turn (`harness plan worktree <spec node>` before each
   dispatch), and the orchestrator stamps that author's file there when it returns (`harness chain stamp
   .harness/worktrees/<spec node>/<file> --agent <author> --run-id <run>`); `harness pr open --node <spec node>`, with
   no authors, commits the draft and opens the node PR; a fresh critic
   reviews that head; the node PR is approved and merged; `harness pr open --phase 2` opens the `p2-spec-s<n>` PR,
   whose approving review is the re-freeze's approval (recorded with `--pr` that PR); `harness merge --pr <n>`, then
   `harness freeze --supersede` applies the draft on the change branch.

## Changing a frozen file

Agents never edit a frozen file; the hooks deny it. A re-freeze goes through a draft (D-45), and the
person's only step is the approval:

1. **Draft.** The file's author (requirements-analyst for `requirements.md`; spec-author for `sdd.md`,
   `contracts/`, `adr/`) writes each changed file whole under `docs/proposals/<change-id>/supersede-<n>/`, at
   its path in the spec folder (`<n>`: one more than the records in `.harness/changes/<change-id>/history/`),
   with the answers folded in and no draft notes. Never `intent.md` (its acceptance is the intent PR), nothing
   outside `requirements.md`, `sdd.md`, `contracts/` and `adr/`, no links; a draft replaces files and removes
   none. Removing a frozen file (supersede an ADR with a new one instead), changing the intent or `dependsOn`
   is a new change, never a re-freeze. When `requirements.md` changes, `sdd.md` is in the draft too.
2. **Stamp and commit.** The orchestrator stamps the draft's `requirements.md`, then `sdd.md`
   (`harness chain stamp docs/proposals/<change-id>/supersede-<n>/<file> --agent <author> --run-id <run>`): the
   stamp records the upstream they will have once applied. When the draft holds `requirements.md` in a plan with
   a `solution-arch` node, drawio-architect amends `docs/architecture/solution.md` where the answer changes it,
   and the orchestrator stamps it too (`harness chain stamp docs/architecture/solution.md`, which follows the
   draft's requirements). It commits and pushes them with a `Harness-Node: <spec node>` line.
3. **Review.** A fresh critic reviews each draft file against the frozen one and records `critic-verdict` on
   the spec node (the node stays complete; three rounds at most); a stamped solution architecture gets a fresh
   review on the `solution-arch` node and is rendered again.
4. **Approve.** The orchestrator posts the draft's diff on the PR and asks the approvers to approve the head
   commit, with the exact `gh pr review` command; it never approves and stops until they have, then records
   the review (`harness gate record … --human --pr <n>`).
5. **Apply.** `harness freeze --supersede` (the orchestrator, or `/freeze`) refuses unless the approval and the
   critic review each name a commit holding the draft, unchanged since, and the spec folder's spec files are
   exactly the recorded ones (no file added beside the draft);
   it copies the draft byte for byte into `docs/specs/<change-id>/`, removes it, keeps the old record in
   `history/` and commits. Phase 3+ verdicts recorded before the re-freeze become stale: `harness plan next` offers
   their nodes again (their dependants wait); an agent node is claimed and its gates recorded again (reviews as
   round 1), and a human gate is approved again;
   `harness plan md` and re-stamped plan files follow when `harness gate verify --gate chain` names them.

A dropped draft is deleted, and the critic reviews the frozen spec again (a solution architecture stamped
against it is stamped again and reviewed on `solution-arch`). A person's own fallback (no agent, no harness
run) is the same draft, written in their own session, then the same review, approval and
`harness freeze --supersede`. A frozen file edited in place is never re-frozen: `harness freeze --supersede`
refuses and `harness gate verify` fails, each naming the draft path; restore the file and write the draft.
