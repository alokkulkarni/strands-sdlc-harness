---
name: squad-coordination
description: How the orchestrator works inside a squad and alongside other features (SDD 12 §4–§5) — roster slots and leases, claiming and giving back nodes, footprints and overlaps, holds and cross-squad approvals, merging the integration branch in, merge locks and auto-merges. Use as the orchestrator.
---

# Squad coordination

Each feature has its own plan, branch and worktrees, but every feature of the platform shares the squads' role slots,
the platform's caps and its merge locks. They meet on the `harness-state` branch (SDD 12 §4). Read your state with
`harness feature status` (your change's entry: its status, overlaps, leases and pending auto-merge, then its phase and
blocked gates) and your squad with `harness squad status --json`.

- **Roster and slots.** The squad's roster says which agents it has and how many `instances` of each role. Read it with
  `harness squad status --json` (`roster`, read from the integration branch), never from the checkout's squad file: a
  change branch cut before a squad change keeps the old file. A shared team's agent (the release-manager) takes a slot
  of the platform's shared team. An agent in no role of the roster cannot be claimed.
- **Claims and leases.** Claim each node with `harness plan claim <node> --run-id <run>` before you dispatch it. The
  claim takes a lease on `harness-state` when the squad has a free instance of the node's role and the platform is under
  its running-node cap; otherwise it refuses, saying the node waits for a slot to free: wait, never run the agent
  unclaimed. The
  lease lasts 15 minutes and `harness run` renews it every 5 minutes while the node runs; an expired lease frees its
  slot. When a node's agent stopped without returning, give the node back with
  `harness plan release --node <id> --run-id <run>` before you claim and dispatch it again.
  `harness plan complete <node> --run-id <run>` frees the slot (renew it meanwhile with `harness plan heartbeat`).
- **Footprints and overlaps.** At plan time `harness feature overlaps` lists module-level overlaps with other features.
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
- **Holds.** A held node waits; tell the tech lead who must act and why (`harness feature status` shows the overlap).
  Only a person releases a hold: the tech lead approves the change's PR with a review saying `unblock <node> <holdId>`,
  and a person runs `harness feature unblock <KEY|CHG-id> --node <id> --ref <review URL>` in a terminal. You never run
  it, and you never edit `harness-state`.
- **Cross-squad approvals.** A person's review counts for one human gate only, and only when its commit has that gate
  waiting: push the plan commit that added the cross-squad node, then ask the other squad's tech leads for a new review
  of that head. Never record a review that is already recorded for another node.
- **Merging the integration branch in.** After an overlapping feature merges, your next build claim refuses until your
  branch contains the integration branch's tip. Merge it in with `git merge` (never rebase, cherry-pick or squash:
  verdicts name commits). Conflicts become a coder node that must end with the tests green. Then run
  `harness gate verify`: a review whose node's inputs or outputs the merge-in changed is reported stale (its diff hash
  moved). Dispatch that node's reviewer again in a new context, so it records a fresh verdict. `harness merge` refuses
  while any review is stale.
- **Merges, locks and auto-merge.** Merge only with `harness merge`: it takes the merge lock of every repository the
  plan touches on `harness-state` and refuses while another feature holds one. When it hands the PR to GitHub's
  auto-merge (regulated always, lite `--auto`), it records the PR on your entry. Once GitHub has merged it,
  `harness feature sync` (yours after each phase, or the intake workflow's) sets the entry `merged`. That frees the
  squad's WIP place and lets acceptance and the release train see the feature.
- **WIP.** `harness squad status` shows the squad's active features against its `wipLimit`. Intake queues work past
  the limit, so if the squad is at its limit, say so before starting a new change.
- **Escalation.** A node you cannot finish (a gate failing three times, a hold or approval only a person can give, a
  budget stop) goes to the squad's tech leads with what you tried. Never work around a gate, a hold or a lock.
