---
name: squad-coordination
description: How the orchestrator works inside a squad and alongside other features (SDD 12 §4–§5) — roster slots and leases, claiming and giving back nodes, footprints and overlaps, holds and cross-squad approvals, merging the integration branch in, and merge locks. Use as the orchestrator.
---

# Squad coordination

Each feature has its own plan, branch and worktrees, but every feature of the platform shares the squads' role slots,
the platform's caps and its merge locks. They meet on the `harness-state` branch (SDD 12 §4). Your state is the
feature's status (your change's entry: its status, overlaps and leases, then its phase and blocked gates) and your
squad's roster. Reading them, the overlaps, the merge and the Jira sync are not in this runtime yet: do your own part
and report each step (contract item 10).

- **Roster and slots.** The squad's roster says which agents it has and how many `instances` of each role. It is read
  from the integration branch (`roster`), never from the checkout's squad file: a change branch cut before a squad
  change keeps the old file. A shared team's agent (the release-manager) takes a slot of the platform's shared team.
  An agent in no role of the roster cannot be claimed.
- **Claims and leases.** The worker claims each node under its run before its agent is dispatched. The claim takes a
  lease on `harness-state` when the squad has a free instance of the node's role and the platform is under its
  running-node cap; otherwise it refuses, saying the node waits for a slot to free: wait, never run the agent
  unclaimed. The lease lasts 15 minutes and the worker renews it every 5 minutes while the node runs; an expired
  lease frees its slot. When a node's agent stopped without returning, the worker gives the node back before it is
  claimed and dispatched again. Completing the node frees the slot.
- **Footprints and overlaps.** At plan time the feature's overlaps list module-level overlaps with other features.
  They are advisory: plan around them and tell the tech lead. At each build claim the harness records the node's
  footprint (its outputs and, in a platform repository, the files of the change's diff) and checks it against every
  in-flight feature. These overlaps block:
  - same files (or the same migrations) in the same squad: the later feature's node waits, `blocked` with
    `blockedReason: overlap`, until the earlier feature merges or a tech lead releases the hold;
  - files owned by another squad, or a contract another squad consumes: the claim adds a `cross-squad-approval`
    human-gate node for that squad's tech leads, and the build node waits for it;
  - a file no squad owns holds the node until `platform.yaml` gives it an owner.
  A squad's build nodes for one repository and stack declare the squad's owned paths as outputs (DEV-098). Two features
  of one squad therefore wait for each other in that repository even when their files differ.
- **Holds.** A held node waits; tell the tech lead who must act and why (the feature's status shows the overlap).
  Only a person releases a hold: the tech lead approves the change's PR with a review saying `unblock <node> <holdId>`,
  and a person unblocks the node in a terminal with that review's URL. You never do, and you never edit
  `harness-state`.
- **Cross-squad approvals.** A person's review counts for one human gate only, and only when its commit has that gate
  waiting: the plan commit that added the cross-squad node is pushed, then the other squad's tech leads are asked for
  a new review of that head. Never record a review that is already recorded for another node.
- **Merging the integration branch in.** After an overlapping feature merges, your next build claim refuses until your
  branch contains the integration branch's tip. It is merged in with a merge commit (never rebase, cherry-pick or
  squash: verdicts name commits). Conflicts become a coder node that must end with the tests green. Then the gate
  check reports a review whose node's inputs or outputs the merge-in changed as stale (its diff hash moved). Dispatch
  that node's reviewer again in a new context, so it reports a fresh verdict. The merge refuses while any review is
  stale.
- **Merges and locks.** Merge only through the harness's merge: it takes the merge lock of every repository the plan
  touches on `harness-state` and refuses while another feature holds one. Nothing is auto-merged (REQ-GOV-005). Once
  the change PR has merged, the change's entry is `merged` (the Jira sync, yours after each phase or the intake
  workflow's, keeps it in step). That frees the squad's WIP place and lets acceptance and the release train see the
  feature.
- **WIP.** The squad's status shows its active features against its `wipLimit`. Intake queues work past
  the limit, so if the squad is at its limit, say so before starting a new change.
- **Escalation.** A node you cannot finish (a gate failing three times, a hold or approval only a person can give, a
  budget stop) goes to the squad's tech leads with what you tried. Never work around a gate, a hold or a lock.
