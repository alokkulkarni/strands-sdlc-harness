---
title: SDD 12 — Squads, platforms and features
status: Carried from sdlc-harness, where it was frozen; here a draft until the M02 freeze
---

> **Carried from sdlc-harness** (commit `21adf8c`). Binding here as adapted by `docs/requirements/carry-over.md` and `docs/sdd/SDD.md`. Parts that depend on Claude Code, GitHub Copilot, plugins, generated files or hooks are superseded by SDD §6–§9 and ADR-0001, ADR-0005, ADR-0006; `harness <command>` reads `sdlc <command>`. Links to diagrams and other files in the text point into sdlc-harness.


# SDD 12 — Squads, platforms and features

![Squads and concurrent features](../architecture/png/a12-squads-features.png)

The harness is organised the way delivery teams already work: a **platform** has several
**squads**, each squad works on **features** as its unit of work, and a **release team** is
shared across the platform's squads (D-21, D-22). Squads are made entirely of agents; people
take part only at defined gates.

## 1. Concepts

| Concept | What it is | Defined in |
|---------|------------|------------|
| Platform | A product area: repos and their shared paths, squads, shared release team, environments, default profile, concurrency limits | `platform.yaml` (schema: `platform.schema.json`) |
| Squad | An all-agent team: agents per role with parallel instances, gate owners, operators, owned paths, Jira projects, MCP scope, budget, WIP limit | `squads/<id>.yaml` (schema: `squad.schema.json`) |
| Feature | A Jira issue (e.g. Feature or Epic) — the unit of work | Jira; mirrored in `.harness/changes/<id>/feature.json` (schema: `feature.schema.json`) |
| Change | The harness record of one feature: plan, freeze, verdicts, evidence | `.harness/changes/<id>/` (SDD 02 §2) |
| Shared team | Agents and approvers serving every squad on the platform (the release team) | `platform.yaml` → `sharedTeams` |
| Platform state | Cross-feature coordination: change-ID counter, feature index, merge locks, release records | `harness-state` branch of the platform repo, or of the product repo in single-team mode (section 4) |

A platform has many squads; a squad has at most `wipLimit` features in flight; one feature is
one change; one change touches one or more repos, each with its own branch and PR (SDD 02 §9).

**Where the files live.** A **platform repo** (for example `alokkulkarni/payments-platform`) holds
`platform.yaml` and `squads/` on its default branch (changed by PR like any file), and platform
state on the `harness-state` branch. When a platform exists, `platform.yaml` is the canonical list
of repos and contracts and replaces `harness.workspace.yaml`; plans of multi-repo features live in
the platform's `coordinationRepo` (default: the platform repo). Product repos point at the platform
from `.harness/config.yaml` (`platform: { repo, ref }`). For a single team, `harness init` writes a
default platform (`.harness/platform.yaml`) with one squad, `default`, that owns every path and whose
gate owners are seeded from `config.yaml`, and creates the `harness-state` branch, from M3
(section 8).

**Platform vs platform team.** A *platform* is a product area (SDD 12). The *platform team* is the
organisation-wide team that owns the harness, `governance/` and the gateway (SDD 04, SDD 13). The
platform team is modelled as its own platform with one squad, `platform-engineering`, whose roster
includes `mcp-engineer`, so its work follows the same rules.

## 2. The squad roster and the people around it

Each delivery role in a human squad maps to agents. **Instances** are concurrency slots per role,
not long-lived bots: the maximum number of nodes for that role running at once across all of the
squad's features. Agents are stateless; every node starts in a fresh context.

Every squad run has a **squad session ID** (`squadSessionId`, `SQS-<squad>-<ULID>`), minted by
`harness run` or by `harness login --squad` (or, when neither ran, by the `agent-session` hook); each
agent invocation is identified by squad session, change ID, agent and agent run ID (SDD 02 §5).

| Squad role | Agents | Default instances |
|------------|--------|-------------------|
| Squad lead | orchestrator | 1 per active feature |
| Business analyst | requirements-analyst, spec-author | 1 |
| Designer | ux-designer, drawio-architect | 1 |
| Developers | stack coders from the squad's stacks (java-engineer, react-engineer, …) (platform-engineering squad: mcp-engineer) | 2 |
| Testers | backend-qa, web-qa, mobile-qa | 2 |
| Documenter | okf-documenter | 1 |
| Reviewers | critic, validator, security-reviewer | 2 (shared by the three) |
| Brownfield (optional) | sdlc-reverse and sdlc-modernise agents | 1 |

The **release team** (release-manager plus the platform's release approvers) is platform-level. Its release-manager
also runs each change's delivery node before the merge (the root Compose file and the product's CI workflow, SDD 02
§3, D-57), so a squad's roster needs no new role. That node is on every change's path to the merge: a platform
whose release team has one release-manager instance raises `instances` when changes queue for it.

**People** (listed in the squad file):

| Role | Decides |
|------|---------|
| Product owners | Accept intents (`intent-accepted`); answer Phase 0 questions; `spec-freeze-approval` (as do tech leads); accept divergences on the change PR (`conformance-accepted`, with a tech lead in regulated); accept features in `test` (`feature-acceptance`: Jira "Accepted" transition in lite, or an approving review on the release PR without Jira and in the regulated profile) |
| Tech leads | `spec-freeze-approval` (as do product owners); `pr-approval` and the second approval of `conformance-accepted` (regulated); `cross-squad-approval` when another squad's change touches their paths or contracts; release overlap holds; escalations |
| SMEs | `sme-rule-confirmation`, `sme-plan-approval`, `parallel-run-approval` (brownfield) |
| Operators | May start and steer the squad's runs interactively (`harness login --squad`). To sign in through a hosted gateway an operator is written `@<login>#<numeric GitHub user ID>` (only in `operators`; the ID is what the exchange matches, SDD 13 §6, D-43); `harness squad validate` warns for an operator without it |
| Release approvers (platform) | Cut `release/<version>` from the integration branch with the accepted features (in the regulated profile the merged features, accepted on the release PRs before production); `prod-release-approval` before the `prod` deploy |

In the regulated profile every role that decides a gate (product owners, tech leads, SMEs, release approvers)
lists at least one GitHub login; `jira:` entries are contacts for Jira mentions and never count as approvers
(owner decision 59).

**Requester.** For a Jira feature, the requester is the person who moved it to the squad's ready
status (recorded at intake; for a feature routed with `harness assign`, §9, the person who ran it); for `harness feature start` or `harness plan create --from-intent`, the
person who ran it (the intent's originator is recorded in its `authors`). In the regulated profile
(owner decision 59) the requester is always a verifiable GitHub identity: the person who starts the change,
who for a Jira feature is the person running `harness feature start <KEY>`. Inside GitHub Actions, on any event but
`schedule`, that is `GITHUB_ACTOR` when it is a user's login (on a re-run, still the original trigger's
`GITHUB_ACTOR`; the re-run's `triggering_actor` is recorded for information only); outside Actions it is the
identity of the person's GitHub token (`gh api user`). With neither, the command refuses and says how to start the
change. Jira's mover is
recorded for information only and decides nothing, as squads list no mapping between Jira and GitHub people. A
scheduled release is requested by the release team's service identity. In the regulated profile the approver of
spec freeze, PR approval, production release and `conformance-accepted` must differ from the
requester, and the approver of `intent-accepted` from the intent PR's author (SDD 10 §5);
`feature-acceptance` is exempt — it is the product owner's decision about their own feature.

Examples: [`specs/examples/squad.yaml`](../../specs/examples/squad.yaml),
[`specs/examples/platform.yaml`](../../specs/examples/platform.yaml).

## 3. Feature lifecycle: Jira and the harness

![Squad operating model](../business/png/b06-squad-operating-model.png)

**Intake.** Three triggers, all creating the same change (in the regulated profile only `harness feature start`
creates it, §2):

| Trigger | Identity | Notes |
|---------|----------|-------|
| `harness feature start <KEY>` | the person running it | Interactive |
| Intake workflow in the platform repo (default every 15 minutes) | squad service identity | JQL per squad: its projects and feature issue types, status = the squad's ready status, label `harness`. Regulated: a service identity is no requester (§2), so intake creates no change; it posts one Jira comment per ready feature saying the requester starts it with `harness feature start <KEY>` |
| Jira automation → a small relay → `workflow_dispatch` of the intake workflow (optional) | squad service identity | The relay holds a token with `actions:write` only — a documented exception (SDD 10 §7). Regulated: as the row above |

Intake picks features in Jira rank order while the squad is under its WIP limit; the rest are
`queued` with a Jira comment (REQ-SQD-007). `harness feature start` applies the same check: past the limit it
queues the feature with the comment and says it starts when a place frees (in the regulated profile, the only way a
feature enters the queue; there a queued feature does not start by itself when a place frees: intake posts that a
place is free, and the requester runs `harness feature start <KEY>` again, which starts it). It allocates the change
ID on the `harness-state` branch
(section 4), snapshots the Jira description (`feature.json` → `snapshot`), creates the branch
`feature/<KEY>-<slug>` from the up-to-date integration branch (`baseBranch`, SDD 02 §6) and the plan. If the description changes later, the orchestrator returns to
Phase 0 for the changed parts.

**Status mapping.** The harness is the source of truth for plan state; Jira for business status,
priority and acceptance. Default `statusMap` (configurable per squad):

| Jira status | Harness state | Written to Jira |
|-------------|---------------|-----------------|
| Ready for squad | intake | — |
| In analysis | phases 0–2 | "Picked up by squad X" with links to the branch and plan; Phase 0 questions mentioning the product owners; spec-freeze approval request |
| In progress | phases 3–6 | Phase summaries, PR links, blockers |
| In review | PR open, gates running | Gate outcomes; PR approval request (regulated) |
| Ready for release | merged, deployed to non-production, acceptance requested or given | Acceptance request; evidence link |
| Released | production release done | Release ID, versions, environments; fix version |
| Blocked | node `blocked`, `paused-budget`, waiting on an overlap or a cross-squad approval | Reason and who must act |

Links between Jira and GitHub use the Jira key in branch names and PR titles (Jira's GitHub
integration) plus a comment with links.

**Questions and answers.** The orchestrator owns Phase 0 and posts its questions as one comment on
the feature mentioning the product owners.

**Human decisions from Jira.** Answers and human verdicts (spec freeze, acceptance, cross-squad
approval; in the regulated profile answers only, as every regulated verdict is a GitHub review, owner decision 59)
are read by `harness feature sync` and count only when **all** of these hold:

1. the author is a listed owner for that decision;
2. the artefact was **not** created through the gateway — the gateway logs every Jira write it
   proxies (issue, comment or transition ID), and sync excludes those, so an agent acting with a
   person's identity cannot produce that person's decision (the log, its intervals and its `since`: SDD 13 §6, D-43);
3. for verdicts, it is a transition into a gate status (e.g. "Spec approved", "Accepted") or a
   structured field, not free text — the harness never transitions into gate statuses itself.

Everything else on the issue is untrusted data (REQ-SEC-006). Recorded verdicts carry the Jira URL
(`harness gate record --human --ref <jira-url>`). On GitHub, only PR reviews and environment
approvals count as human verdicts (SDD 02 §3).

**Sync in both directions.** `harness feature sync` (run by the intake workflow and after each
phase) pushes queued updates from the outbox (`.harness/changes/<id>/jira-outbox.jsonl`), pulls
answers, verdicts and priority changes, and restarts waiting plans whose human gates have passed by
dispatching `harness run` on the plan's executor. A Jira outage never blocks local work
(REQ-SQD-004).

## 4. Scheduling across squads

Features run independently — each has its own orchestrator, state, branches and worktrees — but
share role slots, the platform's concurrency cap and budgets. They coordinate through the
**`harness-state` branch** of the platform repo (of the product repo in single-team mode;
ADR-0003, ADR-0013):

```text
harness-state branch
├── features/<change-id>.json   # index entry per active feature (schema: feature): squad, status,
│                               # footprint, running nodes with runId/holder/lease, overlaps, spend
├── assignments/<KEY>.json      # lite only: `harness assign`'s pointer to its Jira transition (§9, DEV-088)
├── ids/next-change-id          # change-ID counter
├── locks/<repo>.json           # merge lock per repo (schema: state-lock)
└── releases/<release-id>.json  # release records (schema: release-record)
```

`harness init` creates the orphan branch with `ids/next-change-id` (starting at `1`) and `features/`.
Change-ID allocation by `harness plan create` (`CHG-NNNN`, written to `features/<change-id>.json` with
`squad: default`, `status` and an empty `footprint: {}`, allowed until M16) is built in **M3**; role
slots and leases, merge locks, release records and Jira intake come in **M16**.

**Claim protocol** (`harness plan claim`):

1. Fetch `harness-state`. Count unexpired leases per squad role and in total, from all index files.
2. If the squad has a free instance for the node's role and the platform is under
   `concurrency.maxRunningNodes`, add the lease (`node`, `role`, `runId`, `holder`, `leaseUntil`) to
   the feature's index file, commit and push. If the push is rejected, go back to step 1 — re-read
   and re-check capacity; never rebase a stale decision.
3. Then write the node claim in `plan.json` on the feature branch. If that fails, remove the lease
   (compensation). In a multi-repo change the claim is always in the coordination repo's `plan.json`, whichever
   repo the node works in; a node of another repo is claimed only by `harness run --node` (SDD 02 §9, D-40).
4. While the node runs, `harness plan heartbeat` renews the lease (default every 5 minutes, TTL 15).
   Expired leases free their slots. Before M16 a node claim's lease lasts `plan.leaseMinutes`
   (default 60; SDD 02 §3).

Change IDs are allocated with the same optimistic push on `ids/next-change-id`. Because anyone with
write access can edit the branch, CI (`harness gate verify`) recomputes footprints and overlaps from
the actual diffs and does not trust the index alone.

Budgets: each squad is a gateway **team** with a monthly budget; plans keep their own budgets
(REQ-ORC-011). Whichever runs out first pauses the plan.

## 5. Footprint and overlap

A feature's **footprint** is the set of repos, paths, contracts and database schemas it changes.

- **Plan time:** at **module** level (module roots from `harness detect`), plus contracts and
  migrations named in the frozen spec. Overlaps found here are `potential` and advisory: the
  orchestrator plans around them and tells the tech lead.
- **Build time:** at **file** level from the actual diff of each build node before it claims,
  plus declared contracts and schemas. These overlaps block. The delivery node (D-57) counts as a build node here:
  two features changing the root Compose file or the CI workflow overlap like any two build nodes.

| Build-time overlap with an in-flight feature | Rule |
|----------------------------------------------|------|
| Same files, same squad | The later feature's overlapping build node waits (`blockedReason: overlap`) until the earlier one merges or is abandoned (SDD 02 §6), or a tech lead releases the hold with `harness feature unblock <KEY> --node <id> --ref <url>` |
| Files owned by another squad | A `cross-squad-approval` human-gate node for that squad's tech lead, before the build node |
| A contract that other squads consume | `cross-squad-approval` from each consuming squad's tech lead; the contract version changes |
| The same database schema or migrations | Serialised, as for same files |

"Earlier" means the feature whose overlapping build node took its lease first.

**After a merge,** overlapping features **merge the integration branch into** their feature branch (no rebase, so
red → green commit evidence stays intact). Conflicts become a coder node that must end with the
tests green, and the gates of nodes whose inputs changed run again (`harness gate verify` detects
stale verdicts by spec and diff hashes). In a three-level change (D-48, SDD 02 §6) the integration branch is merged into
the change branch only by `harness merge --base`, and a conflict becomes a coder node whose node branch merges the base
and resolves it, through its node and phase PRs.

**Merges** into a repo's base branch are serialised by `harness merge` through `locks/<repo>.json`, or by GitHub's
merge queue where the plan offers it. A multi-repo feature takes its locks in lexical order of
repo name, so two features cannot deadlock. Its repos must share profile and enforcement, and its coordination repo
may provide nothing another of its repos consumes. Before its first merge `harness merge` checks every PR of the
change: none a draft, each repo's required checks green at the verified head (re-running a product PR's gates run
older than the coordination branch's last commit other than the plan-status commit `harness merge` writes), in the regulated profile each PR's approving review, and
`harness gate verify` passing for the whole plan. It then squash-merges each PR itself, never through GitHub's
auto-merge: the other repos' PRs in provider → consumer order from `platform.yaml` (ties by name), the coordination PR
last; it deletes the change's branches only after the coordination PR merges. A merge that fails after others landed
leaves the feature `merging` on `harness-state`; running `harness merge` again retakes the locks, finds the merged
repos from their PRs and re-checks and merges the rest; nothing is reverted automatically. `--auto` is refused for a
multi-repo change (D-40). Node and phase PRs merge into the change's own branches and take no repo lock; every PR
of a three-level change, at every level and in every repo, needs a person's approving review of its head (D-48).

**Declared dependencies (D-30).** Overlap is found from footprints; a dependency is declared. A
consumer change that needs another squad's change (a new contract version, a shared module) lists it
in the `dependsOn` frontmatter of its `intent.md` or `requirements.md`; the consumer's freeze records
the provider file's hash from the provider repo's integration branch (SDD 02 §13). Scheduling and
overlap rules are unchanged, and releases still order repos provider before consumer (REQ-ORC-009).
A change's own chain files (`docs/specs/<change-id>/plan.md`, `plan/`, `conformance.md`) and the repository's
solution architecture (`docs/architecture/`, D-44) are excluded from footprints.

## 6. Releases through the shared release team

In single-team and platform mode a feature's plan ends at **merge into its base branch, non-prod
deploy and documentation**; a production release is repo- or platform-level, never a node in a
change's plan (SDD 02 §6).

The platform's environments are `dev`, `test`, `staging` and `prod`. The same steps apply in both
modes (SDD 02 §6):

1. **Continuous delivery.** Every push to a repo's integration branch deploys to `dev` and `test`
   (`harness-release.yml`, push-triggered). A change's phase-7 release-manager node does not trigger
   deploys: it watches the run for the merge commit and records it (`harness evidence attach --kind
   deploy-record`); in a multi-repo change, each repo's run for its merge commit, one record per repo (D-40). After
   merge the feature moves to "Ready for release".
2. **Acceptance.** The product owner checks the feature in `test` and records `feature-acceptance`:
   with Jira in the lite profile by moving the feature to "Accepted" (`harness feature sync` writes it to the
   feature's index entry, `acceptance`, since the change's own files are history once merged); without Jira, and in
   the regulated profile, by an approving review from a squad product owner on the release PR (step 4) for the
   changes it lists, read directly from the release PR by `harness gate verify --release` (no recorded verdict); in
   the regulated profile, on the release PR of each repository the feature ships in, each read from that release PR's
   current head, and the URLs copied into `releases/<id>.json` as a trace by `harness release record --tier prod`,
   which refuses to record the production deploy while any is missing (owner decision 66; a review goes stale when a
   `bugfix/*` merge moves the release PR's head, and is given again).
3. **Cut.** On the schedule in `platform.yaml` (or on acceptance, or on demand) a release approver
   (a person) cuts `release/<version>` from each repo's integration branch with the merged and
   accepted features; unaccepted ones stay behind feature flags (without Jira, and in the regulated profile, the cut takes the merged
   features and the product owner's review on each repository's release PR accepts them; a feature that is not accepted
   is flagged off or removed through a `bugfix/*`). From M16 `harness-release-train.yml`
   runs `harness release assemble`, which lists the candidates from all squads in
   `releases/<release-id>.json` on `harness-state`, orders repos provider → consumer and opens an
   issue for the release approvers; it never cuts branches.
4. **Release PR, opened at once.** Right after the cut the release-manager opens the release PR
   `release/<version>` → `main` with release notes, the included changes and their evidence links,
   and every accepted divergence with its debt from those changes' conformance registers (SDD 02 §13).
   Before M16 this PR (with release-level deploy records in its body) plus the environment approvals
   is the release record; from M16 also `releases/<release-id>.json`.
5. **Verify.** A push to `release/*` (the cut and every merged fix) deploys to `staging`; the run's `prod` job then waits for approval. Runs on one release share `concurrency: release-<version>` with `cancel-in-progress: true`, so an older pending prod job is cancelled when a fix lands.
   Fixes come through `bugfix/*` branches cut from the release branch; their merge re-runs `staging`.
6. **Production approval.** With `enforcement: github` the `prod` environment's required reviewers
   (release approvers) approve the prod job. With `enforcement: harness-fallback` a release approver
   approves the release PR, and the prod job's first step runs
   `harness gate verify --release <version> --gate prod-release-approval` (SDD 10 §8).
7. **Prod deploy, then merge.** The prod job deploys; after it succeeds a human merges the release
   PR into `main`.
8. **Tag and publish.** On that push to `main` a `harness-release.yml` job tags `v<version>` and
   creates the GitHub release from the release PR's notes. Agents never create tags or GitHub
   releases; a person may, in their own session (SDD 02 §6, D-37 (28)).
9. **Merge back.** The release-manager opens the PR `main` → integration branch; a human merges it.
10. **Jira (M16).** Issues move to Released with the fix version.

The release-manager never cuts, approves, merges or tags, and agents never merge into `release/*`
from the integration branch, nor into `main` (SDD 02 §6).

Feature flags are recommended so features can merge before they are released.

## 7. Status and observability

- `harness squad status` and `harness platform status` read the `harness-state` branch: features by
  squad and phase, WIP, blocked gates, spend, releases. `--html` writes a static status page
  (REQ-SQD-009). A single team has `harness squad status` from M5, without `--html` (§9).
- OpenTelemetry spans and gateway logs carry `squad`, `jira.key`, `change.id` and `agent` (NFR-002), and from D-46
  the change's trace ID; `node.id` is on CLI spans whose command names a node, and on hook spans and gateway logs only
  in node sessions (SDD 10 §9.3; until D-46 no node tag reached the gateway, DEV-094). `harness plan status` shows the
  change's runtime scorecard (SDD 10 §9.5); squad and platform status are unchanged.

## 8. Single-team mode

Without a platform repo, `harness init` (M3) writes `.harness/platform.yaml` and one squad, `default`
(`.harness/squads/default.yaml`), that owns every path, and creates `harness-state` in the product repo. The squad's `gateOwners` and the
platform's release approvers are **seeded from** `.harness/config.yaml` `approvers.*` (`specFreeze` →
`productOwners` + `techLeads`; `smeRules`, `smePlan` → `smes`; `prApproval`, `crossSquad` →
`techLeads`; `prodRelease` → release approvers); after init the platform and squad files are the
source (SDD 02 §3). Its roster is built from the enabled plugins' agents, by role (lead, analyst, designer,
developer with every stack's coder, tester, documenter, reviewer, brownfield); a re-run of `harness init` that enables
more plugins adds their roles and the agents no role lists yet, as a reviewed PR like any squad-file change, and never
removes any (SDD 09 §4, D-44 (16)). Git follows the same
model as platform mode: integration branch `develop` by default, human promotion to `release/*` and
`main` (SDD 02 §6). Jira is optional:
`harness feature start --title "<text>"` (M3 sugar for `harness plan create --title`) creates a change
without a Jira key, and Jira sync is off; without Jira, a squad product owner gives
`feature-acceptance` by an approving review on the release PR for the changes it lists, read directly from the release PR by `harness gate verify --release` (no recorded verdict)
(section 6, step 2).
Releases follow section 6: the plan ends at merge, non-prod deploy and docs; release approvers cut
each release, it is verified in `staging` and approved for `prod`; before M16 the release record is
the release PR plus its environment approvals.

## 9. Commands

| Command | Purpose |
|---------|---------|
| `harness platform validate [--base <ref> --pr <n>] \| codeowners [--check] \| status [--html]` | Check `platform.yaml` and squads (with `--pr`, a PR's approvals; invariants below); platform view |
| `harness platform codeowners [--check]` | Write the CODEOWNERS lines the checkout's platform and squad files render; `--check` fails when the committed file differs, so a PR that changes owners carries its new CODEOWNERS (D-39) |
| `harness squad validate \| status [--html]` | Check one squad; squad view |
| `harness feature start <KEY> \| start --title <text>` | Create the change for a feature (idempotent); `--title` from M3 (D-28; sugar for `harness plan create --title`), Jira keys from M16 |
| `harness feature intake` | Run intake for all squads (used by the intake workflow) |
| `harness feature sync [--change <id>]` | Push the outbox; pull answers, verdicts and priority; restart waiting plans |
| `harness feature unblock <KEY\|CHG-id> --node <id> --ref <review URL>` | Tech lead releases an overlap hold |
| `harness feature overlaps [--change <id>]` | Plan-time overlaps, advisory |
| `harness feature status [<KEY>]` | Feature view |
| `harness plan abandon --reason <text> [--change <id>]` | A person's own command (in the regulated profile the squad's tech leads or product owners, or the requester): end a change that never merged, recording who, when and why on its index entry (SDD 02 §6, D-58) |
| `harness plan heartbeat --node <id> --run-id <run>` | Renew the lease of a running node |
| `harness plan release --node <id> --run-id <run>` | A run that stopped gives its node back (DEV-083) |
| `harness release assemble \| status` | Build a release from accepted features (in the regulated profile merged features, acceptance pending until `release record --tier prod`); release view |
| `harness release record <id>` | Record a repository's cut (`--cut`) and deploy runs (`--tier`, `--run`) in the release record; in the regulated profile `--tier prod` copies the acceptance reviews' URLs as a trace and refuses while any is missing |
| `harness approvals list [--squad <id>]` | The decisions waiting on the caller (or in a squad), each with its link (below); M5 for a single team |
| `harness assign <intent-file \| KEY> --squad <id> [--modules <paths>]` | Route work to a squad (below); M16 |

From M5 a single team has `harness squad validate | status` for squad `default` (`.harness/squads/default.yaml`).
A change is **active** while its `harness-state` index entry is not terminal (`merged`, `ready-for-release`,
`released` or `abandoned`; `abandoned` is written by `harness plan abandon`, SDD 02 §6, or when `plan create` or
`feature start` fails after allocating) and its feature branch exists; from M5
`harness merge` sets the entry `merged`. Status reads each active change's phase and blocked gates from the
`plan.json` on its branch and shows spend as unknown until M16. `--html` and `harness platform` come with M16.

**In the editor (D-31, D-33, REQ-SQD-010).** `sdlc-core` ships chat commands for the same work, in Claude Code and
Copilot (as user-invocable skills). Each runs the CLI above and changes squad files only through a PR:

| Command | What it does | Runs | Milestone |
|---------|--------------|------|-----------|
| `/squad-new` | A guided conversation (roles and instances, people, owned paths, Jira projects, MCP scope, budget, WIP limit) that writes `squads/<id>.yaml` in the platform repo, adds it to `platform.yaml` `squads` and opens a PR | `harness squad validate`, `harness platform validate` | M16 |
| `/squad-edit <id>` | Change a squad's roster, people, owned paths, budget or WIP limit, as a PR: single team, `.harness/squads/default.yaml` in the product repo, PR to its integration branch; with a platform, `squads/<id>.yaml` in the platform repo | `harness squad validate` (and `harness platform validate` with a platform) | M05 (`default`), M16 |
| `/assign <intent or feature> <squad>` | Route work to a squad (below) | `harness assign` | M16 |
| `/squad-status [<id>]` | Features by phase, WIP, blocked gates, spend and the approvals waiting in the squad | `harness squad status`, `harness approvals list --squad <id>` | M05 (single team), M16 |
| `/approvals` | The decisions waiting on the person asking, each with its link | `harness approvals list` | M05 |

**`harness assign`** (M16):

- A **Jira feature** is assigned only to a squad that lists its Jira project; otherwise the command refuses and says to
  move the issue in Jira. It moves the issue to the squad's ready status with the `harness` label through the gateway,
  as the caller (the gateway logs the write, so it never counts as a human decision, §3), and intake records the caller
  as the requester (§2). In lite the command leaves an assignment record on `harness-state` (`assignments/<KEY>.json`:
  the caller's GitHub login and the Jira transition it made), a pointer that intake takes as the requester only when
  Jira's history and the gateway's write log bear it out, never as identity on its own. In the regulated profile
  intake starts nothing (§3) and no assignment record is read or written: the command says the requester starts the
  feature with `harness feature start <KEY>`. If Jira is unreachable the command fails and nothing changes.
- **Intents** keep D-30's acceptance rules (SDD 02 §13). Before acceptance, anyone who can push the intent's branch may
  run `harness assign intent/<slug>.md --squad <id>`, which commits the new `squad:` there. `intent-accepted` reads the
  squad from the intent at the reviewed commit and counts only a product owner of that squad approving a head that
  contains the final `squad:` line: an approval of an earlier head never carries over. In the lite profile a product
  owner may still accept their own intent (SDD 10 §5). An accepted intent, or one whose PR has merged, is refused
  (open a new intent for the other squad) (D-39).
- It never refuses for the **WIP limit**: it reports the squad's active features against `wipLimit`; intake queues
  work past the limit with a Jira comment (in the regulated profile `harness feature start` does, §3, REQ-SQD-007).
- With `--modules`, it lists module-level `potential` overlaps, advisory as at plan time (§5): modules outside the
  squad's owned paths (whose files will need `cross-squad-approval` at build time) and modules in the footprints of
  in-flight features. It adds no plan node; `cross-squad-approval` stays a build-time rule from the actual diffs.

**`harness approvals list`** identifies the caller by their `gh` login and lists the decisions they may give, from
the squad's `gateOwners` and the platform's release approvers (SDD 02 §3), read from the base branch (SDD 10 §5,
D-35). With `--squad <id>` it lists every decision waiting in that squad, whoever may give it (for `/squad-status`).

| Item | Source |
|------|--------|
| Clarification questions | `## Q<n>.` sections without a non-empty `**Answer:**` or `**Waived:**` line in an active change's `clarifications.md` (product owners) |
| `intent-accepted` | Open `intent/*` PRs without an approving review by a product owner |
| Human gates (`spec-freeze-approval`, `sme-*`, `parallel-run-approval`, `cross-squad-approval`, regulated `pr-approval`) | Human-gate nodes of an active change's `plan.json` whose dependencies are done and that have no verdict |
| `conformance-accepted` | Open change PRs whose `conformance.json` has a row that is not `met` and no accepting review |
| `feature-acceptance` | Without Jira (from M10) and in the regulated profile, open release PRs listing changes no product owner has accepted; with Jira in lite (M16), features in the "Ready for release" status |
| `prod-release-approval` | From M10: release PRs and `prod` deployments waiting for a release approver |

It leaves out what the caller may not give under SDD 10 §5 in the repo's profile (for example, in the regulated
profile, the requester's own spec freeze, PR or release). Each item has its gate, its change, intent or release, and a
link (PR, file or Jira URL).

Invariants, each with the milestone that designs its control:

- The commands never record an approval or merge; M04's hooks enforce it (`deny-direct-merge` and
  `deny-agent-approval`, SDD 03 §6). Change PRs merge through `harness merge`; squad-file and intent PRs are
  merged by a person.
- Squad files change only by PR, reviewed per file by owners read from the PR's base branch (D-35, D-39): a squad's
  file by that squad's tech leads; a new or deleted squad file, `platform.yaml` and the CODEOWNERS file by the
  platform's release approvers (single team: `.harness/squads/default.yaml` and `.harness/platform.yaml` the same way).
  A PR that adds to a squad's owned paths a path overlapping one another squad owns on the base also needs that
  squad's tech leads, so moving paths needs both squads, whichever file changes. CODEOWNERS is rendered from the
  platform and squad files, so a PR that changes what it renders (a squad's tech leads, a squad added or removed)
  carries the new CODEOWNERS and needs a release approver too: who approves a squad's file is a release-approver
  matter. Approvals are reviews of the PR's head; comments do not count, except owner decision 23's lite "Approved"
  comment by the PR's author. In the regulated profile the approver is not the PR's author (its GitHub login); when a
  file's only owner is the author, a release approver who is not the author approves instead, and with none the check
  fails closed and says to add one (REQ-GOV-006). `jira:` owners cannot be code owners: they are left out and
  counted, and a governed file with no GitHub owner fails both
  `harness platform codeowners --check` and `harness platform validate --pr`. `enforcement: github` enforces it with
  CODEOWNERS (which GitHub reads from the base) and required code-owner reviews; in every mode
  `harness platform validate --base <ref> --pr <n>` passes only when each changed file has an approving review of the
  PR's head by one of its owners. A base with no platform file governs nothing yet: the check passes with a notice,
  and the PR that adds the first platform file is merged by the repository's admin.
- Intents keep D-30's acceptance rules; they move to another squad only before acceptance (D-39).
