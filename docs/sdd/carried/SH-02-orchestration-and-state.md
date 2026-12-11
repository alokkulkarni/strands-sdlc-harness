---
title: SDD 02 — Orchestration and state
status: Carried from sdlc-harness, where it was frozen; here a draft until the M02 freeze
---

> **Carried from sdlc-harness** (commit `21adf8c`). Binding here as adapted by `docs/requirements/carry-over.md` and `docs/sdd/SDD.md`. Parts that depend on Claude Code, GitHub Copilot, plugins, generated files or hooks are superseded by SDD §6–§9 and ADR-0001, ADR-0005, ADR-0006; `harness <command>` reads `sdlc <command>`. Links to diagrams and other files in the text point into sdlc-harness.


# SDD 02 — Orchestration and state

![Orchestration flow](../architecture/png/a04-orchestration-flow.png)

## 1. Phases

| # | Phase | Agents | Entry | Exit (gates) |
|---|-------|--------|-------|--------------|
| — | Intent (optional, D-30) | the originator (any person with write access), with requirements-analyst in intent mode from M5 | `harness intent new --title <t>`, before any change exists | intent PR open from `intent/<slug>`; `intent-accepted`: an approving review on that PR by a squad product owner, checked and recorded by `harness intent accept` (§13) |
| — | Intake | orchestrator | `harness plan create` (or its M3 sugar `harness feature start --title`), or `harness plan create --from-intent <file>` for an accepted intent; from M16 a Jira feature in the squad's ready status (`harness feature start <KEY>` or the intake workflow, SDD 12 §3) | change ID allocated, feature record created, feature branch cut from the up-to-date base branch (§6) |
| 0 | Clarify | orchestrator | request received | `clarified`: questions answered or waived, recorded in `clarifications.md` |
| 1 | Requirements | requirements-analyst | clarified | ACs written in `docs/specs/<change-id>/requirements.md`; `critic-verdict` |
| 2 | Specification | drawio-architect (`solution-arch`: the solution architecture, §13), then spec-author, then human freeze | requirements done | `docs/architecture/solution.md` written or amended, which the spec follows (§13); `docs/specs/<change-id>/sdd.md`, `contracts/`, `adr/`; `critic-verdict`; `spec-freeze-approval` (human-gate node, given on the `p2-spec` phase PR, §6) → `spec-freeze.json` |
| 3 | Design | ux-designer (the architecture is designed in phase 2, §13) | frozen spec | design spec, tokens; `critic-verdict` |
| 4 | Test first | backend-qa ∥ web-qa ∥ mobile-qa | design done | failing tests committed; `tests-red-first`, `critic-verdict` |
| 5 | Build | coders in parallel worktrees, each on its node branch (§6), each writing its deployable component's `Dockerfile` and `.dockerignore`; then the release-manager's delivery node (§3, D-57) | red tests | the node's plan file filled before its first code commit, departures recorded (§13); tests green; `critic-verdict` per node; on the delivery node the root Compose file and the product's CI workflow written or amended, `delivery-valid` and `critic-verdict` |
| 6 | Verify | security-reviewer, validator, critic | build, delivery (phase 5) and docs (phase 8) done | `security`, `validator` (with the conformance register, §13), `critic-verdict` on PR delta |
| 7 | PR and release | orchestrator, release-manager | verified | PR open with evidence; `conformance-accepted` passes on the PR (§13); merged into the feature's base branch (in a three-level change by `harness merge` after a person's approving review, in every profile, §6); the push-triggered `harness-release.yml` run deploys the merge commit to `dev` and `test`, and the release-manager node watches that run and records it (`harness evidence attach --kind deploy-record`; `gates.mustPass: []`); the node never triggers deploys. Agents never merge into `release/*` from the integration branch, nor into `main`. The plan ends here (only the release-manager's phase-7 node runs after the merge; in a plan of the earlier model laid out before D-56, phase 8 too), in single-team and platform mode: production releases are repo/platform-level, never a node in a change's plan (§6; SDD 12 §6) |
| 8 | Document | okf-documenter, drawio-architect | after phase 5 (its delivery node included) and before phase 6, so its docs ship in the change PR (§6; merged, in a plan of the earlier model laid out before D-56) | OKF bundle + diagrams updated; `docs-valid`, `critic-verdict` |

Phases 3–5 contain as many nodes as the plan needs; the table shows the default
template. Brownfield mode (`harness plan create --mode brownfield`) inserts phases B1–B7 before
phase 1 (section 8). Other templates (`--template`):

- `smoke` — phases 0–2, 6 and 7 **with** a spec freeze, for a text-only change (for example a docs
  or config file); used by the M05 smoke and testing-guide CP3. The validator maps each requirement
  to the changed file location (REQ-AGT-005).
- `docs-only` — brownfield B1–B5 only, **no** freeze (`specFreeze: null` in plan and evidence); the
  plan's `mode` is `as-is`.
- `migration`, `upgrade` — brownfield templates; the plan's `mode` is `migration` or `upgrade`.

## 2. State: `.harness/` (ADR-0003)

State is split into **repo-level** state and **per-change** state, so changes on different
branches never collide and a merged change's records become history.

```text
.harness/
├── config.yaml                       # repo-level: profile, budgets, executors, approvers, git, gateway
├── platform.yaml                     # repo-level, single-team mode only: default platform, squad `default` (SDD 12 §8)
├── squads/default.yaml               # repo-level, single-team mode only: squad `default` (SDD 12 §8, §9)
├── re/                               # repo-level: reverse-engineering outputs (SDD 05), regenerated
├── audit/                            # repo-level: local hash-chained buffer before shipping (M13); git-ignored (D-38)
└── changes/<change-id>/              # per change (one feature branch)
    ├── feature.json                  # Jira key, squad, footprint (schema: feature.schema.json)
    ├── jira-outbox.jsonl             # pending Jira updates (SDD 12 §3)
    ├── clarifications.md             # Phase 0 questions and answers
    ├── spec-freeze.json              # hashes of docs/specs/<change-id>/ files, approver, timestamp, supersedes
    ├── plan.json                     # the DAG (schema: harness-plan.schema.json), with the change's trace ID (`trace.traceId`, SDD 10 §9.2)
    ├── verdicts/<node>.<gate>.json   # gate verdicts (schema: gate-verdict.schema.json)
    ├── traceability.json             # validator output (schema: traceability.schema.json)
    ├── conformance.json              # conformance and divergence register (schema: conformance-register.schema.json, §13)
    ├── evidence/                     # evidence.json + attachments (schema: evidence-pack.schema.json)
    ├── runs/<run-id>.json            # per node run: agent runs, models, tokens, cost and its source, durations, denials, errors (schema: run-record.schema.json; written by `plan complete`, `plan release`, an expired lease's next `plan claim`; harness-only, SDD 10 §9.2)
    └── link.json                     # in another repo of a multi-repo change, the only file here (schema: change-link.schema.json, §9)
.harness/tmp/ · .harness/cache/ · .harness/worktrees/ · .harness/audit/ · .harness/repos/   # git-ignored, `init` adds them (tmp/sessions/: agent sessions, §5; tmp/trace-content/: the local opt-in of SDD 10 §9.4; repos/: clones of a multi-repo change's other repos, §9)
intent/<slug>.md                      # repo-level: intents before they become changes (§13)
```

The change's specs live on its feature branch in **`docs/specs/<change-id>/`**: `requirements.md`,
`sdd.md`, `contracts/` (OpenAPI/AsyncAPI) and `adr/`, plus the human-readable chain artifacts
`intent.md` (when the change started from one), `plan.md` with one `plan/<node-id>.md` per build
node, and `conformance.md` (§13). Concurrent changes therefore never write the
same spec files. In phase 8 okf-documenter folds the accepted content into `docs/knowledge/` (after the build and before verify, §6; in a
three-level change on its `p8-docs` branch; after the merge only in a plan of the earlier model laid out before D-56);
the per-change files stay as history.

**Path shorthand:** elsewhere in this design and in agent prompts, `.harness/<file>` for a
per-change file (clarifications, spec-freeze, plan, verdicts, traceability, conformance, evidence, runs)
means `.harness/changes/<change-id>/<file>` (so `.harness/evidence/…` is
`.harness/changes/<change-id>/evidence/…`). The `harness` CLI resolves the active change from
the current branch (`.harness/changes/*/plan.json` whose `branch` matches), so agents never
build these paths by hand.

Per-change records are committed with the change so reviewers and auditors see them in the PR.

**Profile.** `.harness/config.yaml` `profile` is the only source of the profile; plan, evidence and
run records copy it, and `platform.yaml` / squad files and the workspace manifest's
`repos[].profile` only supply the default that `harness init` copies into that repo's
`config.yaml`; after init the config is the only source.

## 3. The plan DAG

The plan covers **all phases**, 0 to 8 (and B1–B7 in brownfield mode).
`harness plan create` writes the Phase 0–2 nodes at the start (with drawio-architect's `solution-arch` node between
requirements and spec, §13; as do `harness feature start <KEY>` and intake); `harness plan extend` adds
design, test, build, verify, release and document nodes after the freeze. `specFreeze` is
`null` until the freeze node completes, and no phase 3+ node can become `ready` while it is
`null`.

`harness plan create --mode greenfield|brownfield [--template smoke|docs-only|migration|upgrade]` (the
plan records the brownfield variants `as-is`, `migration` and `upgrade` as its `mode`, set by the
template; §1) fetches the base branch,
refuses to start from `main`, cuts the feature branch, allocates the change ID on `harness-state`
(SDD 12 §4) and writes the plan. Plan-level fields include `baseBranch` (the branch the feature was
cut from and its PRs target), `mode`, `template` and `trace` (the change's W3C trace ID, minted here and never changed, SDD 10 §9.2, D-46), besides `branch`, `profile`, `squad` and `jiraKey`;
`branching` (`three-level` for a change planned with `--branching three-level`, the default once M20e builds the orchestrator's method, owner decision 136; absent: the earlier model, §6), `phases[]`
(per phase with a writer node: `{phase, branch, pr, status}`, `status` one of `open` (branch cut), `pr-open`, `merged`, written by `plan claim`, `harness pr open` and `harness merge`) and `pr` (the change PR); each `pr`, the node's too, is `{number, head, review}`: the number from `harness pr open`, the merged head and the approving review's URL from `harness merge` (§6);
and `intent` (`{path, sha256, acceptanceRef}` of the accepted intent when the plan was created
`--from-intent`, otherwise `null`).
`harness feature start --title <text>` (M3) is sugar for `harness plan create --title <text>`.

Each node:

| Field | Meaning |
|-------|---------|
| `id` | Stable ID, e.g. `N05-java-impl-accounts` |
| `kind` | `agent` (default) or `human-gate` |
| `agent` | Canonical agent ID (`kind: agent` only) |
| `description` | What the node must do, in one or two sentences |
| `approvers` | GitHub users/teams who may pass it (`kind: human-gate` only), copied from the squad's `gateOwners` (*Approvers* below); checks read `gateOwners` from the base branch and accept only people on both lists (D-35) |
| `phase` | `0`–`8` or `B1`–`B7` |
| `inputs` / `outputs` | Paths read / written |
| `dependsOn` | Parent node IDs |
| `gates` | Gates checked **on this node's own output** before it can complete |
| `executor` | `any` or a specific executor (section 4) |
| `repo` | Workspace repo the node works in (multi-repo plans, section 9); a node of another repo than the coordination repo runs with `harness run --node <id>` in a worktree of that repo (section 9) |
| `isolation` | `none` or `worktree`; `worktree` for every writer node of a three-level plan (an output outside `.harness/changes/<change-id>/`, §6) |
| `branch` / `pr` | A writer node's node branch (cut by `plan claim`) and its PR, `{number, head, review}`: the number from `harness pr open`, the merged head and approving review from `harness merge` (§6) |
| `history` | A writer node's earlier node branches whose PRs merged, each `{branch, pr}`: `harness plan reopen` appends the node's `branch` and `pr` before it moves the node to a `-r<k>` or `-s<n>` branch, and nothing removes them; the `branching` check reads them beside `branch` and `pr` (D-51) |
| `status` | `pending → ready → running → awaiting-gates → complete`, or `failed`, `blocked`, `paused-budget`; a writer node of a three-level change passes through `awaiting-merge` (gates passed, its PR waiting for a person's approval and `harness merge`, no lease) before `complete` (§6) |
| `claim` | `{runId, executor, leaseUntil}` while running |
| `attempts` / `maxAttempts` | Gate-failure retries so far / limit (default 3) |
| `blockedReason` | Why a `blocked` node is blocked (`attempts-exhausted`, `overlap`, `cross-squad`, `role-unavailable`, `budget`, `human`) |
| `dispatch` | Copilot cloud-agent mapping `{issue, pr}` (ADR-0012) |
| `budgetUsd` | Optional per-node cap |

**Tests own a new module's build files (DEV-196, folded in by D-46).** `harness plan extend` gives each stack's
tests node its module's test directories and, for a module whose root has none of the stack's build-file markers
yet, the module's build files and its code directory (for failing stubs), so the red run can build; the stack's
build node, which depends on it, always owns the same files and extends them. One table per stack holds the build
files, the markers (those `harness detect` reads), the tester, the coder and the code and test directories; adding
a stack is one row. Go, Python and Ruby (D-46) are rows like the others (SDD 01 §1 lists their files, stubs and red
runs); every stack's red run writes a report `harness gate verify` reads (JUnit XML, or TRX for .NET), and the new
stacks' reports are JUnit XML, the format `harness trace build --results` reads.

**The docs node owns the repository-root files the spec names (owner decision 122, D-48).** The frozen `sdd.md`'s
module layout (spec-author writes one line per built stack, `<stack>: <dir>/ (<build file>)`) may hold one more line
listing the files at the repository root the change creates or changes. Its form is exact: one line, outside fenced
code blocks, that starts `root: ` and continues with plain file names separated by `, ` (for example `root:
.env.example, README.md, .gitignore`). `harness plan extend` reads only that line of the frozen file and adds each
listed name to the outputs of the change's docs node (okf-documenter's `docs` node, phase 8), so a requirement on
them can be delivered and `plan complete` accepts the node's changes to them; it never guesses an owner. It refuses,
with the expected form: two such lines; a `root:` written in a list item, in backticks or in a fenced block; a name
with a `/` or `\`, under `.harness/`, `.`, `..` or empty; a file `harness init` owns wholly (`CLAUDE.md`, `AGENTS.md`,
`.mcp.json`); a build file a tests or build node owns; a delivery file (a component's `Dockerfile` or `.dockerignore`, a
file the `delivery:` line lists or the delivery node owns by default, below). `.gitignore`, which `init` only adds lines to, may be listed:
`plan complete` then refuses a docs-node change that removes a line `harness init` writes. When the line lists files
and the plan has no docs node, `plan extend` refuses naming the files and the cause (`sdlc-docs` not enabled, or a
template without phase 8 such as `smoke`). In a three-level change the files are written on the docs node's branch
and reach the change branch through `p8-docs`, before verify (§6); in a plan without `branching` the docs node owns
them as well and runs before verify too (D-56); in a plan laid out before D-56 phase 8 runs after the merge, so verify
does not see them there (residual of the earlier model). A
re-freeze that changes the `root:` line is followed by `harness plan extend --replan`, which re-derives the docs
node's outputs while it is unclaimed.

**The delivery node (D-57, owner decisions 146–148).** A plan that builds a deployable component gets one more phase-5
node: `harness plan extend` adds `N<k>-delivery` (agent `release-manager`) after every build node; the docs-diagrams
node (or, without it, the docs node) depends on it, and the phase-6 nodes depend on it directly as well as through the
docs. Its gates are `delivery-valid` (release-manager's `gates.produces`, kept to phase-5 nodes by the phase filter
below, so its phase-7 node keeps `gates: []` and a plan laid out before D-57 still passes `plan validate`) and
`critic-verdict`, which `plan extend` adds as an extra node gate. Deployable stacks are the backend service stacks
(Java, .NET, Go, Python, Ruby) and React; mobile apps never (fastlane ships them, SDD 08 §6). Templates with phase 5
(greenfield, brownfield, migration, upgrade) get it; `smoke` and `docs-only` do not. It runs before the merge; the
release-manager's phase-7 node is unchanged.

- **Components and their files.** A component is a module root `plan extend` uses for a deployable stack (from
  `harness detect` or `--root`; `./` the repository root). Its `Dockerfile` and `.dockerignore` belong to the build
  node whose outputs cover its directory (a module in its own directory: that node owns the directory already; a module
  at the root: `plan extend` adds `Dockerfile` and `.dockerignore` to its outputs; two deployable components at the
  root are refused, one image per directory), and so does a Dockerfile elsewhere that a Compose service at the base
  builds with that component's directory as its context (decision 148: engineers keep their own component's delivery
  files). Every other delivery file is the delivery node's. Every component's `.dockerignore` leaves out `.env*` and
  `.harness/`, and a root component's also `docs/` (the report checks its lines for these patterns and fails one
  that lacks them). The report's hash of a build context is a fixed rule, not Docker's: the SHA-256 of the sorted
  list of tracked paths under the component's directory with their blob hashes, leaving out `.harness/` and, for a
  root component, `docs/`, `.github/`, the files the `root:` line lists and the delivery node's outputs, so the
  report's own commit and the docs node's later files never stale it.
- **The `delivery:` line.** spec-author writes one line in the frozen `sdd.md`'s module layout of every change that
  builds a deployable stack (the critic's spec rubric fails a spec without it), read like the `root:` line above:
  outside fenced code blocks, starting `delivery: `, then either `none (<reason>)` or entries separated by `, ` —
  component directories, each a component as defined above and ending in `/`, and repository-relative files (for
  example `delivery: api/, web/, compose.yaml, .github/workflows/ci.yml`). The directories are the components that
  ship an image (a deployable module left out ships none); the files are the delivery files the change creates or
  changes, which the validator traces to this line as the harness's required deliverables. `none (<reason>)` (a
  library, a command-line tool) adds no delivery node and `plan extend` prints the reason. `plan extend` refuses, with
  the expected form: two such lines; one in a list item, in backticks or in a fenced block; `none` without a reason; a
  path that is absolute, holds `..` or `\`, or lies under `.harness/`; a harness file (`CLAUDE.md`, `AGENTS.md`,
  `.mcp.json`, `.github/workflows/harness-*.yml`, `.github/workflows/copilot-setup-steps.yml`, `.github/agents/`,
  `.github/hooks/`); a file a tests or build node owns or the `root:` line lists; a directory that is not a
  component; a line with files and no directory (a change that ships no image says `none`). In a multi-repo change an
  entry may name another repository of the change as `<repo>:<dir>/` or `<repo>:<file>`.
- **Outputs.** The delivery node's outputs are the line's files, plus the delivery files the inventory's finder (SDD
  05 §2) finds at the base outside every tests and build node's outputs and the harness files above, plus
  `compose.yaml` when neither holds a Compose file at the repository root, plus `.github/workflows/ci.yml` when
  neither holds a product workflow and the inventory finds no other CI system's file. So an existing delivery file
  the change did not list is still the node's to fix when the check fails on it.
- **A spec without the line.** `plan extend` cannot tell a spec frozen before D-57 from one the review let through
  without it, so it fails closed: a plan with a build node for a deployable stack whose frozen spec has no
  `delivery:` line is refused, in every repository of the change, naming the line (or `none (<reason>)`) for a
  re-freeze to add. A spec frozen before D-57 and not yet extended pays one re-freeze; a library says `none`.
- **Refusals and existing plans.** A plan with a component while `sdlc-release` is not enabled, or release-manager is
  in neither the squad's roster nor the platform's shared teams, is refused naming the fix. A plan extended before
  D-57 ships keeps its layout; `plan extend --replan`
  adds or removes the delivery node only as the frozen spec's `delivery:` line says, and leaves a plan whose spec
  has no line as it is. Adding or removing the node changes the phase-5 layout, so it takes `--replan`'s rule for a
  stack change (no phase 3–8 node used yet).
- **Multi-repo (§9).** Each repository with a component gets its own delivery node (`repo` set, outputs by the rule
  above in that repository), depending on that repository's build nodes; the security node depends on each. Unprefixed
  entries are the coordination repository's; a repository the line names through `<repo>:` entries follows them, and
  one a present line does not name gets a delivery node only for components whose directory holds a Dockerfile at
  its base (none: no delivery node), so a library repository is left alone; the files-only refusal applies per
  repository. `delivery: none (<reason>)` applies to every repository. Each node writes its own
  report.
- **Where it runs.** Only in Host mode, where a Docker daemon answers (SDD 08 §3, §4): `harness run` does not start it,
  nor the security node of a plan that has one, in the runner image or in GitHub Actions (detected as for
  `models.access: bedrock`, SDD 08 §5), and `harness plan dispatch --executor copilot-cloud` does not dispatch them;
  each says to run the node in Host mode. The GitHub-issue fallback (ADR-0012) therefore cannot finish such a change
  alone. Before the node starts, the orchestrator checks that the person's `gh` login has the `workflow` scope (`gh
  auth status`), which pushing and merging a workflow file need (SDD 10 §7).
- **What the node does.** It reads the delivery files already there first and keeps them working, then writes or
  amends the root Compose file (one service per component, built from the component's directory, each with a health
  check and no `profiles`; supporting services such as a database from pinned images with theirs; values only from
  `${VAR:-placeholder}` defaults, never secrets and never `.env` or `.env.example`, which the docs node writes later; a
  service that cannot start in a check, such as one needing a private image or an external network, goes under a
  Compose profile, which `up` without profiles leaves out) and the product's CI workflow (`pull_request` into the
  integration branch and `release/*` only; top-level `permissions: contents: read`; no `secrets.`; no
  `pull_request_target`; every `uses:` pinned to a full 40-hex commit SHA; one job per component: its stack's build,
  tests and lint); the pin, `pull_request_target` and `secrets.` rules bind the workflow files it creates, while an
  existing workflow is only linted. As a phase-5 node it fills its plan file (`plan/<node-id>.md`, §13) first, like a
  build node. It commits its files, runs `harness delivery verify --node <id>` (SDD.md §4.1) and records
  `delivery-valid` from its report (§5).
- **When the check fails on a component.** A component's image that does not build, or that has no Dockerfile, is its
  build node's to fix; the delivery node cannot change it. The orchestrator stops and gives the person `harness plan
  reopen <build node> --reason <the report's cause>` (reopening a complete node is the person's, DEV-209); in a
  three-level change, where that node's PR merged into `p5-build` and the phase has no PR yet, `harness plan reopen
  <build node> --conflict --reason <cause>`: D-57 extends `--conflict` to a phase cut that is not merged and has no
  PR yet (a `-r<k>` node branch cut from the open phase branch, its PR into it again; no merge of the change branch
  is needed). The delivery node
  goes back to `pending`, its attempts not counted, until the build node is complete again, then resumes on its own
  node branch and merges the phase branch in (§6). A report made stale by a later change (§5; a merge of the base, a
  reopened build node) reopens the delivery node the same way.

**A dry run of `plan extend` (D-58, owner decision 152).** `harness plan extend --dry-run [--root <stack>=<dir>]…
[--replan]` prints what `plan extend` with the same options would do and writes nothing: no fetch, lock, file,
commit, push or ref. It needs no freeze. It reads the plan as committed at the checkout's `HEAD` on the change branch,
the config and squad as `plan extend` reads them, in a platform the integration branch as last fetched
(`origin/<integration>`, never fetched; `--root` and `--replan` are refused there as `plan extend` refuses them), the
modules `harness detect` finds in the working tree and the `--root` given. With the freeze recorded it reads the
frozen `sdd.md` as `plan extend` does. Before it, it reads the draft from the first of: the spec node's worktree; the
tip of the spec node's recorded branch, then of the `p2-spec` phase branch (a three-level change, where the worktree
is gone once the node's PR has merged, and the change branch has the file only once the `p2-spec` PR has), each from the local or
remote-tracking ref as last fetched; the checkout's working-tree `docs/specs/<change-id>/sdd.md`, uncommitted edits
included. A working-tree or worktree copy is read under the size limit `plan extend` applies, and a symbolic link or a
path outside that checkout is refused. It names what it read (the file, the commit or working tree, its SHA-256,
frozen or draft). It prints each node it would add (with `--replan`, re-derive or replace) with its ID, phase, agent,
outputs, dependencies and gates, which shows the files the `root:` line gives the docs node and the delivery node's
files; then every refusal the real run would give, each with its fix: all it finds, not only the first, except where a
refusal leaves nothing to derive (a stack with no module root: it names the `--root` to give and the nodes it could
not work out). A draft that builds a deployable stack and has no `delivery:` line is listed as a refusal; "runs after
the freeze" is not listed, since the spec is named a draft instead. With no draft at all (before phase 2) the `root:`
and `delivery:` lines are reported as not written yet, not as refusals, and the root files and delivery files show
once a draft exists. The output is advisory, and its first line says so: the `plan extend` run after the freeze reads
the frozen file, the modules and the roster as they are then, and nothing the dry run printed binds it. It exits 0
when it lists no refusal and as a refusal does when it lists one. The orchestrator's existing `harness plan extend`
grant covers it; its method runs it to show who owns which file before phases 1 and 2 are spent, and again on the
draft before the freeze; a person may run it too. `--json` gives `{dryRun: true, plan: <the commit read>, spec:
{path, source, sha256, frozen} or null, added, replaced, replanned, skipped, notWritten, refusals}` (CLI output, not
a schema).

### Gate semantics

- An agent's `gates.produces` lists the gate verdicts that agent records (reviewers, testers).
- An agent's `gates.mustPass` lists the gates that must pass **on that agent's own output**
  before its node can complete (post-conditions).
- A node's `gates` = the agent's `mustPass` ∪ `produces`, filtered by profile, mode **and phase**
  (for example `evidence-complete` only in regulated; `characterisation-green` only on B7;
  `equivalence` only on the cutover node; `citations` only on brownfield / as-is nodes; `delivery-valid` only on a
  phase-5 node, D-57). A plan may
  add extra node gates (B5 nodes, and a brownfield `solution-arch` node, carry `citations` this way; the delivery
  node `critic-verdict`); `plan validate` rejects only missing
  ones.
- **Preconditions are expressed only through `dependsOn`:** a coder node depends on the QA
  node whose `tests-red-first` gate passed; the phase-6 nodes depend on the delivery node (D-57); the phase-7 nodes
  depend on the security and validator nodes.
- Every gate ID comes from one enum (`gateId` in the schemas).

`harness plan validate` rejects: cycles; unknown agents; agent nodes whose `gates` miss the
agent's `mustPass`/`produces`; human-gate nodes without approvers; phase 3+ nodes that do not
depend (directly or transitively) on the freeze node (when the plan has one; `docs-only` plans —
brownfield B1–B5 — have no freeze, and their evidence records `specFreeze: null`).

### Execution rules

- `harness plan next` returns nodes whose parents are `complete` (REQ-ORC-004).
- A node is claimed by writing `claim` and committing; a stale lease can be reclaimed. Until M16 a
  lease lasts `plan.leaseMinutes` (default 60); from M16 heartbeats (5 minutes) and a TTL
  (15 minutes) take over (SDD 12 §4).
  Concurrent executors resolve races through git (push rejected → refetch → retry). In a three-level change the
  claim of a writer node also cuts and pushes its phase and node branches and adds its worktree (§6).
- `harness plan complete <node>` succeeds only when every gate in the node's `gates` has a
  passing verdict; otherwise the node returns to `running` with the findings as feedback, up to
  `maxAttempts` (default 3), then `blocked` (`blockedReason: attempts-exhausted`) for a human. In a three-level
  change a writer node whose gates pass becomes `awaiting-merge`, and `complete` once `harness merge` has merged its PR
  into its phase branch; `plan next` returns a node only when its parents are `complete` and every parent that is a
  writer node of another phase has its phase PR merged into the change branch, and so has every writer parent of
  another phase of a human-gate parent (§6, D-51).

### Human-gate nodes

Spec freeze approval, SME rule confirmation, SME approval of the migration plan, parallel-run
approval, PR approval (regulated) and cross-squad approval are `human-gate` nodes. Intent acceptance
(before a plan exists) and conformance acceptance (on the change PR) are not nodes either: like
feature acceptance, `harness gate verify` reads them from their GitHub artefacts (§13). Feature
acceptance and production release approval are not nodes of a change's plan: they belong to the
release (§6; SDD 12 §6). Verdicts are recorded by
`harness gate record --human` from a GitHub artefact — a PR review or an environment approval by one
of the node's approvers (comments do not count) — or from a Jira artefact that meets the rules in
SDD 12 §3 (a transition or structured field by a listed approver, not created through the gateway),
with `reviewer.kind: human` and the artefact URL. The orchestrator (or a workflow) records them;
agents never record human verdicts on their own judgement.

**Approvers** come from one place: the squad's `gateOwners`, and the platform's release approvers, as they
are on the base branch, never on the change branch (D-35, SDD 10 §5).

| Gate | Approvers |
|------|-----------|
| `spec-freeze-approval` | squad `productOwners` ∪ `techLeads` |
| `sme-rule-confirmation`, `sme-plan-approval`, `parallel-run-approval` | squad `smes` |
| `pr-approval` (regulated), `cross-squad-approval` | `techLeads` (for cross-squad: the other squad's) |
| `intent-accepted` | `productOwners`; regulated: not the intent PR's author |
| `conformance-accepted` | `productOwners`; regulated: one product owner **and** one tech lead, two different people, neither the requester |
| `prod-release-approval` | platform release approvers (`sharedTeams` release team) |
| `feature-acceptance` | `productOwners` |

In single-team mode `harness init` writes `.harness/platform.yaml` and squad `default`
(`.harness/squads/default.yaml`), whose
`gateOwners` and the platform's release approvers are **seeded from** `.harness/config.yaml`
`approvers.*` (`specFreeze` → `productOwners` + `techLeads`, so it also seeds the approvers of
`intent-accepted` and `conformance-accepted`; `smeRules`, `smePlan` → `smes`;
`prApproval`, `crossSquad` → `techLeads`; `prodRelease` → release approvers). After init the
platform and squad files are the source.

## 4. Executors

The same plan runs on any executor. The executor decides *how* a node runs, not *what*.

| Executor | How nodes run | Model binding used (SDD 04) |
|----------|---------------|-----------------------------|
| `claude-code` | Orchestrator is the main session; nodes run as subagents (nesting ≤3). | `claude-code` |
| `claude-code-headless` | `claude -p` in Actions via `anthropics/claude-code-action@v1`; same plugins. For a change with nodes of other repos, `harness run` runs the orchestrator and those nodes as `claude -p` sessions itself, each such node through `harness run --node` (section 9). | `claude-code` |
| `copilot-ide` | Coordinator custom agent with `agents:` runs nodes as subagents; nesting needs `chat.subagents.allowInvocationsFromSubagents`. | `copilot-ide` |
| `copilot-cli` | Main agent runs custom agents as subagents; `/fleet` for parallel nodes. | `copilot-cli` |
| `copilot-cloud` | `harness plan dispatch` creates one sub-issue per ready node, assigned to the cloud agent with the node's custom agent and model (ADR-0012). | `copilot-cloud` |
| `macos-host` | A placement, not a tool: Claude Code or Copilot CLI running on a Mac, for iOS nodes. | binding of the tool used |

In a three-level change (D-48, §6) a writer node on `copilot-ide` or `copilot-cli` runs in its worktree through
`harness run --node <id>`, one at a time, instead of as an in-session subagent or a `/fleet` member; on `claude-code`
it runs as a subagent in the worktree the `node-worktree` hook hands out.

`harness models validate` checks that every executor an agent lists has a binding for the
agent's model alias. Agents that fan out (`repo-cartographer`) do not list `copilot-cloud`
(no subagents there). Coders list QA agents in `invokes` for the red→green loop; where the
executor cannot run subagents, the coder runs the existing tests itself instead. The delivery node (§3), and the security node of a plan that
has one, need a Docker host, which only Host mode gives (SDD 08 §3, D-57): `harness plan dispatch --executor
copilot-cloud` does not dispatch them and `harness run` does not start them in the runner image or in Actions; each
says why.

The cloud agent pushes to `copilot/*` branches and opens draft PRs. The dispatcher targets
the node's PR at the change's feature branch; the orchestrator merges node PRs into it after
their gates pass. In a three-level change (D-48, §6) the dispatcher creates the node's phase branch first and gives
it as the agent's base (`base_ref` of the agent tasks API, `base_branch` of the issue assignment; both public
preview), so the node's PR targets its phase branch; its `copilot/*` branch is the node's branch, and `harness merge`
merges the PR after the node's gates pass and a person's approving review, like any node PR.

## 5. Gates and the critic

The critic is a **gate**, not a live teammate (ADR-0005, C-04).

1. When a node finishes, the orchestrator stamps its chain artifacts (`harness chain stamp`, §13) and
   invokes the reviewers its `gates` require (critic,
   validator, security-reviewer) in **new** contexts, with the node's outputs and the frozen spec.
2. Each reviewer records its verdict with `harness gate record --node <id> --gate <gate>`
   (JSON on stdin; schema: gate-verdict). Reviewers have no file-editing tools; they write only
   through the harness CLI (`gate record`, `trace build --out`, `evidence attach`).
3. The orchestrator calls `harness plan complete <node>`, which refuses while any gate is
   missing or failing.
4. Local hooks (events mapped per platform in SDD 03 §6):
   - **the orchestrator's stop** (`Stop` as a main session, `SubagentStop` as a subagent) is blocked
     while a node it dispatched is neither complete nor escalated (`require-verdict`);
   - **a reviewer's stop** (`SubagentStop`, or `Stop` as a main session) is blocked until that reviewer
     has recorded its verdict (`verdict-written`);
   - authors' `SubagentStop` is **not** gated — the author finishes, then review starts.

   Each hold is once (D-38): a stop the hook already held (`stop_hook_active`) goes, so no session is
   trapped, and `harness plan complete` and `gate verify` remain the control. Escalated is `blocked`;
   a plan paused at, or past, its budget holds nothing.
5. Final enforcement: the required check `harness gate verify` in Actions re-checks verdicts,
   spec integrity and evidence on the PR. Branch protection makes it mandatory. In a multi-repo change each repo's PR
   runs it: the coordination repo's checks the whole plan, reading each node repo's change branch; another repo's
   finds its link record (section 9) and checks that repo's part against the coordination repo's record: its nodes
   complete with passing verdicts and outputs unchanged between review and merge-back, the phase-6 security and
   validator verdicts covering that repo's head, their red commits there, and every commit a node's except the link
   commit, merge-backs and merges of the base. Phase 6 covers every repo of the change: one scan report per repo,
   traced locations naming their repo, the critic's review of each repo's delta. A node's commits are resolved in the
   repo its `repo` names (D-40). In a three-level change a merge-back is the node PR's merge into its phase branch
   (§6, §9).

### Identity and separation of duties (D-27)

- Every squad run has a **squad session ID** `squadSessionId` (`SQS-<squad>-<ULID>`), minted by
  `harness run` (and, for interactive sessions from M15, by the exchange that `harness login --squad` signs in through, D-43) and exported to
  hooks and the CLI as `HARNESS_SQUAD_SESSION_ID`. If it is unset (an interactive run without
  `harness run` or `harness login`, before M15), the `agent-session` hook — or `harness gate record`
  if no hook ran — mints `SQS-<squad or default>-<ULID>`, caches it in
  `.harness/tmp/sessions/current` and reuses it for the session.
  `harness plan dispatch --executor copilot-cloud` mints one per dispatched node and writes it into
  the issue body.
- Every agent invocation is an **agent session** `{squadSessionId, changeId, agent, agentRunId}`,
  written `<squadSessionId>/<changeId>/<agent>/<agentRunId>`. `agentRunId` is the platform payload's
  subagent ID (`agent_id`, both CLIs, spike H-2), recorded on `SubagentStart` (Claude Code) or on a
  subagent's first event (Copilot, which has no `SubagentStart`); a main session the launcher or
  `--agent` names is a run by its `session_id` (D-38). The hook records it under
  `.harness/tmp/sessions/`. Run records carry `squadSessionId` and `agentRunId`, and the trace's join keys: trace ID,
  change, node, squad session, agent run and identity (SDD 10 §9, D-46); which node an agent run belongs to is the
  rule of SDD 10 §9.2.

**Attestations.** A gate in the node agent's own `gates.produces`, recorded on that agent's own
node, is an attestation: recorded with `reviewer.kind: tool` (optional `session`) and the report of
the check the agent ran, and re-checked mechanically by `harness gate verify` instead of by
comparing sessions.

| Gate | Recorded by | `harness gate verify` re-checks |
|------|-------------|---------------------------------|
| `clarified` | orchestrator | `clarifications.md` answered or waived |
| `tests-red-first` | QA agents, mcp-engineer | the red commit fails |
| `characterisation-green` | characterisation-tester | the suite passes on legacy |
| `docs-valid` | okf-documenter | `harness docs validate` passes |
| `delivery-valid` (D-57) | release-manager, on its phase-5 delivery node | the node's report that `harness delivery verify` wrote (`evidence/delivery-report/<node-id>.json`) passed every step and lists every component; at the change's own head (its merged head under `--release`, never the release head) the delivery files are the report's set with the same SHA-256 and each component's build context has the report's hash (the fixed rule of §3: tracked paths and blob hashes under its directory, less `.harness/` and, for a root component, `docs/`, `.github/`, the `root:` files and the delivery node's outputs) (a later change to either, or a new delivery file, makes it stale); CI has no Docker, so the report is read, never re-run (a stated residual: the check trusts the report the CLI wrote) |
| `equivalence` | characterisation-tester | the diff report is within tolerances |
| `security` on the security-reviewer's own node | security-reviewer | scan results attached; in a plan with a delivery node, a Trivy JSON report per image whose `ArtifactName` is an image ID that node's report (or its `--build-only` record) names, one for every image (D-57) |
| `validator` on the validator's own node | validator | `traceability.json` and `conformance.json` attached; `harness conformance verify` passes (§13) |

**Reviews.** A review is a verdict on *other* nodes' output: `critic-verdict` always; `validator`
and `security` when recorded about authors' nodes. It has `reviewer.kind: agent`,
`reviewer.session` and `authors[]` — the agent sessions of the runs SDD 10 §9.2 attributes to the reviewed node (on a
reviewer's own node, to each of its `dependsOn` nodes), of any agent but the orchestrator, whose commits the
`agent-session` hook recorded fall in base..`reviewedCommit` and change the node's outputs as `plan complete` reads them
(not its verdicts or evidence); for a node whose agent does not commit (the orchestrator commits its files), its agent's
attributed runs (D-47, owner decision 115). A run with no record of its commits is never taken on its own: `gate
record` lists the attributed runs without one, ready to name in `authors` — refusing when no author is found, noting
them beside the authors otherwise — and a named author must be a run the hooks recorded (DEV-172's residual aside: an
agent with no recorded run at all) — plus `changeId`, `reviewedCommit` and `diffHash`. `harness gate verify` requires the same `changeId`, and a reviewer `agent` and
`agentRunId` different from **every** author's (fresh context).

**Who may record.** An agent may run `harness gate record --gate X` only if X is in its own
`gates.produces`; the orchestrator also for `clarified` and for human verdicts (`--human`). Nothing
else. Authors' `bashAllow` lists exact `harness` subcommands, and `harness merge` is
orchestrator-only; the `bash-allowlist` hook enforces both mechanically.

## 6. Git lifecycle (D-26, D-48)

Product repos have three kinds of long-lived branch, set in the `git` block of `.harness/config.yaml`
(`integrationBranch`, `releaseBranchPrefix`, `protectedBranches`, `stateBranch`). `protectedBranches`
is derived by default as `[main, <integrationBranch>, <releaseBranchPrefix>*]`; `harness init` writes
the derived list.

| Branch | Role | Who writes to it |
|--------|------|------------------|
| `main` | Production | Humans only, by merging a release PR |
| Integration branch (default `develop`) | Where features are cut from and merged back; deploys continuously to `dev` and `test` | `harness merge` (change PRs); humans |
| `release/<version>` | Release candidate cut by a release approver from the integration branch with the accepted features (in the regulated profile the merged features, accepted on the release PR before production); verified in `staging`; deployed to `prod` after `prod-release-approval`; merged to `main` by a human after the prod deploy, then tagged `v<version>` by a workflow | Humans; `harness merge` for a `bugfix/*` branch cut from that release |

- **Before starting.** `harness plan create` / `harness feature start` fetch, cut the feature branch
  from the up-to-date integration branch (or from a `release/*` branch for a fix to a release candidate
  in `staging`), and record it as the plan's and feature record's `baseBranch`. They refuse to start from
  `main`.
- Branch per change: `feature/<KEY>-<slug>` when the change comes from a Jira feature (e.g.
  `feature/PAY-123-card-limits`), otherwise `feature/CHG-NNNN-<slug>`; bugfixes use `bugfix/…`. This is the
  **change branch**; under it each change has phase and node branches (below).

### Branches of a change: node, phase, change (D-48, ADR-0018)

This subsection applies to a plan with `branching: three-level` (below, "Which model"); a plan without it keeps the
earlier rules of this section. Every writer node works on its own branch with a PR into its phase's branch; every
phase that has writer nodes has its own branch with a PR into the change branch; the change branch has its PR into
the base branch. Every branch is pushed, every merge is a PR merged by `harness merge`, and nothing is merged locally
(owner decisions 117–120).

A **writer node** is an agent node with an output outside `.harness/changes/<change-id>/` and the register's rendering
`docs/specs/<change-id>/conformance.md`, both the change's state (D-52): the requirements, solution
architecture, spec, design, tests, build, delivery (D-57) and docs nodes, and in brownfield the B1–B3 and B5–B7 nodes. The clarify node
(the orchestrator's `clarifications.md`), the reviewers' nodes (verdicts, traceability, scan reports) and the
release-manager's phase-7 node (a deploy record) write only the change's state, so they are not writer nodes and have no
branch. `harness plan extend` and `plan create` give every writer node `isolation: worktree`; `plan validate`
rejects a three-level plan's writer node without it.

| Level | Name | Cut from | PR into | Commits on it | Merged by `harness merge` |
|-------|------|----------|---------|---------------|---------------------------|
| Change | `feature/CHG-NNNN-<slug>`, `feature/<KEY>-<slug>`, `bugfix/…` | the base branch, by `plan create` | the base branch | the harness CLI's own commits (state, `plan create`'s, a re-freeze's); merges of approved phase PRs; merges of the base (`harness merge --base`) | squashed, after the change's gates and a person's approving review, in every profile |
| Phase | `<change branch>--p<phase>-<name>`, e.g. `feature/CHG-0007-card-limits--p4-tests` | the change branch's head, by `harness plan claim` of the phase's first writer node | the change branch | merges of approved node PRs only | with a merge commit, after every writer node of the phase is complete and a person's approving review |
| Node | `<change branch>--<node-id>`, e.g. `feature/CHG-0007-card-limits--N07-tests-api` | the phase branch's head, by `harness plan claim` | the phase branch | the node's agent, in the node's worktree; the CLI's commit of the node's outputs (`harness pr open`) | with a merge commit, after the node's gates pass and a person's approving review |

- **Names.** Phases: `p1-requirements`, `p2-spec`, `p3-design`, `p4-tests`, `p5-build`, `p6-verify` (a migration's
  parallel-run plan), `p8-docs`; brownfield `pB1-discover`, `pB2-map`, `pB3-rules`, `pB5-as-is`,
  `pB6-migration-plan`, `pB7-characterise`. Only a phase with a writer node gets a branch (phases 0, 7 and B4 have
  none). A node reopened after its PR merged (below) works on its name with `-r<k>` appended (`--N07-tests-api-r2`),
  `<k>` its run's number from 2, and its phase on `--p4-tests-r<k>` the same way; a re-freeze run uses `-s<n>`, `<n>`
  the draft's supersede number (§7). `--` separates the levels because git cannot hold a branch `a` beside `a/b`.
  **Finding a branch's change and level:** a branch belongs to the change whose plan's `branch` it equals or
  extends with `--<suffix>`, the longest such plan branch winning (the rule the CLI and the hooks already use for node
  worktrees); its level is the plan's record of it (the node's `branch`, the plan's `phases[]`), never the name alone.
- **Claim cuts the branches.** `harness plan claim <node>` of a writer node fetches, cuts the phase branch from the
  change branch's head when the phase has none yet, cuts the node branch from the phase branch's head, pushes both,
  adds the worktree `.harness/worktrees/<node-id>/` on the node branch and records them. A node is ready (`plan next`)
  only when every parent is `complete` and every parent that is a writer node of another phase has its phase PR
  merged into the change branch (and so has every writer parent of another phase of a human-gate parent, such as a
  migration's parallel-run plan before its cutover). A node whose phase branch was cut before such a parent's phase
  merged is still claimed, its node branch from the phase's tip, and the claim says that its agent first merges the
  change branch into its node branch, so its own node PR brings that merge (the hooks allow a node's agent exactly
  that merge, in its own worktree on its node branch); a parent of the node's own phase whose PR is not on the phase
  branch, or a merge whose head the plan does not record, is refused; a branch the plan records is never cut again,
  and one gone from origin is refused (D-51). A phase's nodes run in parallel on their own branches. A
  `copilot-cloud` node gets no node branch from the claim (the cloud agent makes its own, below).
- **Where the node's agent runs.** On Claude Code the orchestrator dispatches the writer node's agent with
  `isolation: worktree`, and the `node-worktree` hook (`WorktreeCreate`, sdlc-core, SDD 03 §6) hands Claude Code the
  claimed node's prepared worktree instead of letting it cut a `worktree-agent-*` branch. The hook's input names no
  agent or node, so the orchestrator names it first: right before every dispatch of a writer node's agent (the first,
  an author's next round, a dispatch on resume) it runs `harness plan worktree <node>`, which refuses unless the node
  is claimed and `running` under a live lease (or is the spec node holding a live re-freeze draft claim on its
  `-s<n>` branch, §7; D-51), re-adds the worktree from the pushed node branch when it is missing (a resume on another
  machine), and records that node as the next to hand out (under `.harness/tmp/`), replacing a turn still pending. The
  hook takes that turn once, atomically (it renames the turn file), and locks the worktree for the agent it starts
  (`git worktree lock --reason "harness node-worktree <node-id> agent-<agentId> pid <CLAUDE_PID>"`, the agent's ID from
  the hook input's `name`); it fails (Claude Code then refuses to start the agent) when no node is pending or the
  worktree is locked already (in use). Claude Code locks only the worktrees it makes itself, never one a hook made (M20
  spike), so the lock is the hook's own: on `SubagentStop` the `node-worktree` hook releases the lock whose reason
  names the stopping agent's `agent_id`, and `harness plan worktree` clears a lock whose pid is no longer alive (a
  session that ended without stopping its agent), saying so (owner decision 135, D-51). Two dispatches in one message
  run their hooks at the same moment; the lock lets one of them through. So the
  orchestrator dispatches writer nodes one after another, and they run in parallel in the background. A dispatch
  with `isolation: worktree` that is not a writer node's fails the same way. An agent handed another node's worktree
  (a turn replaced before its dispatch) cannot commit there unless it is that node's agent; when it is (two nodes of
  one agent), its commits carry its own node's trailer and fail the `branching` check (residual: caught at verify,
  not at the commit). A person's own session, and a session outside an active three-level change, get the worktree
  Claude Code would make (`.claude/worktrees/<name>/` on `worktree-<name>` from `HEAD`). Claude Code never removes a
  worktree such a hook made; `harness merge` removes a node's worktree and local branch when its PR merges. On
  Copilot CLI and IDE, which have no such hook, a writer node runs as a session `harness run --node <id>` starts in
  its worktree (the D-40 mechanism, §9, for every writer node): `harness run` runs ready writer nodes that way between
  orchestrator sessions, one at a time, and in the IDE the orchestrator stops and gives the person the command. The
  Copilot cloud agent is dispatched with the node's phase branch as its base (`base_ref`, ADR-0012, §4); its
  `copilot/*` branch is that node's branch, recorded from its PR, and its commits need no trailer (its PR is the
  node's). Its checkout finds no `running` node on its branch, so the hooks it runs keep the earlier rules; the
  node PR's review and the `branching` check are the control there. A node of another repo has the same three levels
  in that repo (§9).
- **State lives on the change branch.** The change's **state paths** are `.harness/changes/<change-id>/**` (plan,
  claims, heartbeats, verdicts, evidence, run records, freeze records, clarifications), `docs/specs/<change-id>/plan.md`
  and the `plan/<node-id>.md` of a node not yet claimed and of a node of another repo (`harness plan md`; a claimed
  same-repo node's plan file belongs to its node branch, where its coder fills it, and `plan md` never rewrites it on
  the change branch), and `docs/specs/<change-id>/conformance.md` (`harness conformance build`). They are written only
  on the change branch, and only by the CLI: every CLI command that writes state commits and pushes it itself, with
  the plan writer's loop (fetch, fast-forward, write, commit, push; on a rejected push, undo, refetch and retry), one
  writer at a time per checkout (a lock), refusing unless the main checkout is on the change branch. Run in a node
  worktree, the CLI resolves the change through the main checkout and writes there, never on the node branch. The
  orchestrator writes `clarifications.md` by hand and commits it with `harness state commit -- <path>…`, which takes
  state paths only; it runs no `git commit` or `git push` in a three-level change. `harness merge` fetches and
  fast-forwards the local change branch after each merge it makes. No non-merge commit of a node or phase branch
  changes a path under `.harness/changes/<change-id>/`. Besides state, the CLI's own commits on the change branch are
  `plan create`'s (with `--from-intent`, the intent's move to `docs/specs/<change-id>/intent.md`, the file hashing to
  the plan's `intent.sha256`) and `harness freeze --supersede`'s (§7: it copies a merged draft into
  `docs/specs/<change-id>/` and removes its `docs/proposals/<change-id>/supersede-<n>/` folder; accepted when the spec
  files it writes hash to the freeze record it writes and equal the draft it removes).
- **Commits.** Semantic: `type(scope): summary` — `feat`, `fix`, `test`, `docs`, `refactor`, `chore`, `build`,
  `ci`. Test commits precede implementation commits (red → green). A node's commits carry its `Harness-Node:
  <node-id>` trailer (§13).
- **A writer node, step by step.** (1) Claim; `harness plan worktree`; dispatch. (2) When its agent stops, `harness pr
  open --node <id>` commits the node's uncommitted outputs on its node branch (only the paths in its `outputs`, with
  its trailer; an agent without `git commit` leaves its files uncommitted), stamps its chain artifacts there
  (`harness chain stamp`, §13) and renders the solution architecture there when the node is `solution-arch`, pushes,
  and opens the node's PR as a draft into its phase branch (`gh pr create --draft --base <phase branch> --head <node
  branch> --body-file <generated>`), recording `pr.number`. `harness chain stamp`, `harness docs render` and `harness
  docs diagram export --check` take the node worktree's paths. (3) The reviewers its gates require review that head
  in new contexts; a verdict recorded on a writer node takes its `reviewedCommit` and `diffHash` from the node
  branch's head (the plan records the branch), not from the checkout the reviewer runs in, and a QA agent's red
  commit is read on the node branch. (4) `harness plan complete <node>` checks the verdicts against the node branch's
  head (each verdict's commit an ancestor of it, the node's outputs unchanged since); after the node PR merges, the
  change-level verify reads them through the merge commit's second parent, as for commit windows (§13). The node
  becomes `awaiting-merge` (no lease held). (5) `harness pr open --node <id>` again posts or updates one comment
  listing the node's gate verdicts, rendered from the verdict files, and marks the PR ready. (6) A person approves;
  `harness merge --pr <n>` merges it and the node is `complete`. The comment informs the person; `harness merge` reads
  the verdict files, never a comment, a status or a check, so nothing an agent posts can unblock a merge
  (`deny-direct-merge` also denies agents' status and check writes, SDD 03 §6).
- **Phase and change PRs.** `harness pr open --phase <p>` opens the phase's PR once its last node PR has merged (an
  approval binds the head, so a phase PR opened earlier would go stale with each node merge), with one comment of the
  phase's verdicts and human gates. `harness pr open --change` opens the change PR as a draft when the first phase PR
  merges; `harness pr open --change --ready`, run when every other node is complete, runs `harness evidence build
  --pr <n>`, writes the plan's completion mark (the commit `harness merge` wrote before D-48) and marks the PR ready,
  so the change PR's head does not move after the person approves it. Any later commit on the change branch makes
  that approval stale, and the orchestrator asks again.
- **Merging at each level.** `harness merge --pr <n>` (orchestrator only) takes the PR's level from the plan's record
  of its head branch and refuses a PR whose base and head are not a recorded node → its phase, phase → change or change
  → base pair; for a node of another repo it takes the repo from the plan (§9). At every level it requires the PR
  open, not a draft, mergeable, its head the commit it verified (bound with `--match-head-commit`), and an approving
  review of that head by a listed approver: the latest decisive review of each approver as `harness merge` reads it
  today, a review of an earlier commit counting for nothing (never a time); in the lite profile the PR author's Comment
  review whose first line is "Approved" counts, because GitHub refuses an author's approval and the agents open PRs
  with the person's `gh` identity (owner decision 23, SDD 12 §9); in the regulated profile the approver is not the
  requester. The approvers of node and phase PRs, and of the lite change PR, are the squad's `techLeads` and
  `productOwners`; of the regulated change PR, `pr-approval`'s; a phase PR whose human gate is given on it (below)
  also needs that gate's approver. Approver lists are read from the base branch (D-35). It records `{number, head,
  review}` (the merged head and the approving review's URL) in the node's or phase's `pr`. No profile auto-merges and
  `--auto` is refused (owner decision 119).
  - **Node PR** — `harness gate verify --node <id>` passes at the head (the node's gates, outputs, plan file and
    commits on its branch); merged with a merge commit (`gh pr merge --merge --match-head-commit --delete-branch`),
    then the node is `complete`.
  - **Phase PR** — every writer node of the phase `complete`, the human gates given on it recorded, and `harness gate
    verify --phase <p>` passing; merged with a merge commit.
  - **Change PR** — as before D-48: `harness gate verify` on the whole change (with the `branching` check, below), the
    required checks green, every phase merged; squashed into the base branch (`--squash --delete-branch`); the
    regulated profile also needs branch protection's required review and checks on the base (SDD 10 §8). A
    multi-repo change's PRs merge in order without `--delete-branch` (SDD 12 §5, D-40).
  GitHub checks are required only on the change PR. On a node or phase PR a reported check is advisory (listed in the
  verdicts comment, never a reason to merge or to refuse): a tests node's PR is red by design, and `harness merge`
  runs that level's verify itself; product repos may limit their CI to PRs into the base branch. Node and phase merges
  are merge commits, never squashes, because verdicts, red-first commits and a build node's commit window name the
  node's own commits (§5, §13); only the change PR is squashed into the base, as before.
- **Waiting for a person.** The orchestrator dispatches every ready node first, then stops, naming each PR waiting
  for an approval with the command (`gh pr review <n> --approve`; in lite, when the person authored the PR, `gh pr
  review <n> --comment --body "Approved"`); it never waits in a loop. `harness plan status` and `harness approvals
  list` list the PRs waiting at every level. On the next run the orchestrator runs `harness merge --pr <n>` for each
  approved PR. Approvals come in batches only where PRs wait at once (the node PRs of one phase); every phase boundary
  and every chain of nodes inside a phase waits for a person. A typical two-stack greenfield change with a UX design
  node takes 17 approvals in about 14 sittings: requirements node, `p1`; solution-architecture node, spec node, `p2`
  (the freeze); design node, `p3`; the two tests nodes, `p4`; the two build nodes, `p5`; the two docs nodes, `p8`;
  the change PR; and, since D-57, the delivery node after the build nodes in `p5` (18 approvals in about 15 sittings). Each fix after a later review adds a node PR and a phase PR.
- **Changes requested, conflicts.** A person who requests changes on (or will not approve) a node PR, or a node PR
  GitHub cannot merge (its phase branch moved), sends it back: `harness plan reopen <node>` moves an `awaiting-merge`
  node back to `running` on its own branch (not counted in `maxAttempts`), and the orchestrator gives the author the
  review's URL and, for a conflict, has it merge its phase branch into its node branch; its gates are reviewed again
  (round `<r>`, delta) and it returns to `awaiting-merge` with a new head for the person. On a phase or change PR,
  the orchestrator reopens the node whose output must change: for a node whose PR has merged and whose phase has
  merged, `plan reopen` cuts `<node branch>-r<k>` from a phase branch `<phase branch>-r<k>` cut from the change
  branch's head, and the fix goes up through a node PR and that phase's PR; while the node's phase PR is still open
  (changes requested on it, or a conflict) a plain `plan reopen` is refused, naming `plan reopen --conflict` (below),
  which fixes it on that open phase branch (D-51). Either way the node's merged branch and PR move to its `history`. A phase PR that conflicts with the change branch (the base, or another
  phase's `-r<k>` fix, merged in after the phase was cut) is resolved on a node of that phase reopened on its original
  phase branch: `plan reopen --conflict` cuts `<node branch>-r<k>` from that phase branch (refused unless the node's
  merged PR head is on it), the node's agent merges the change
  branch into it and resolves the conflict, and its node PR into the original phase branch updates the open phase
  PR.
- **Human gates on the PR of what they approve.** A human gate whose subject is a phase's output is given on that
  phase's PR, and that one review is both the gate and the phase PR's approval when the approver is on both lists:
  `spec-freeze-approval` on the `p2-spec` PR (and a re-freeze's on its `p2-spec-s<n>` PR, §7), `sme-rule-confirmation`
  on the `pB3-rules` PR, `sme-plan-approval` on the `pB6-migration-plan` PR, `parallel-run-approval` on the
  `p6-verify` PR. `pr-approval` (regulated), `conformance-accepted` and `cross-squad-approval` are given on the change
  PR, as before. Such a gate is recorded before its phase PR merges: `harness gate record --human --pr <n>` refuses a
  PR that is not the one the plan records for that gate, binds the review to that PR's recorded head (the plan's
  `phases[].pr`), not to an ancestor of the checkout's `HEAD`, and checks the approval binding (DEV-099's rule A: the
  gate waiting, its parents complete) against the change branch's plan, while what the gate approves (the spec, the
  rules register, the migration plan, the parallel-run plan) is read at the reviewed head and the change's evidence
  on the change branch. Then `harness merge` merges the phase PR.
- **The base moves.** The base is merged into the change branch only by `harness merge --base` (the CLI's own merge
  commit, no rebase); on a conflict it refuses, and the orchestrator plans a coder node whose node branch merges the
  base and resolves it, through the node and phase PRs (a conflict in `docs/architecture/solution.md`, D-44 (7), goes
  the same way, on drawio-architect's node branch or by a person in their own session on that branch). Agents never
  run `git merge`, `pull`, `rebase`, `cherry-pick`, `revert` or `am` on a change or phase branch; a node's agent may
  merge its phase branch, the base or the change branch into its own node branch (the change branch: a `--conflict`
  fix, or a node claimed on a phase branch cut before a parent's phase merged; D-51). Updating a phase or change PR from its base on GitHub
  (`gh pr update-branch`) is denied in a three-level change in every session, a person's own too, for the PRs the
  plan records as a phase or change PR, and for a PR it cannot tell (named by URL or branch, a computed number, GraphQL
  `updatePullRequestBranch`) (SDD 03 §6, `deny-direct-merge`; owner decision 151); the base reaches the change branch
  only through `harness merge --base`.
- **Enforcement.** The hooks (`deny-default-branch`, `deny-direct-merge`, `node-worktree`, `bash-allowlist`, SDD 03
  §6), reading the plan from the main checkout's change branch, deny an agent's commit outside the node branch of a
  running node whose agent it is, every agent push, and every agent merge into a shared branch; the CLI's own git
  writes are not tool calls, as for the re-freeze (D-45 (5)). The control that depends on no agent is the
  `branching` check of `harness gate verify` (`--gate branching`, a check like `chain`, not a gate ID), run by
  `harness merge` at every level and by the required check on the change PR (not under `--release`, whose changes'
  branches are gone; the release verify reads each change's merged PR): every first-parent commit of the change branch
  after its fork from the base is a merge of a phase PR, a merge of the base, a commit of state paths only, or one of
  the CLI's own commits above; every first-parent commit of a phase branch is a merge of a node PR; no non-merge
  commit of a node or phase branch changes `.harness/changes/<change-id>/`; every non-merge commit of a node branch
  (but a cloud agent's) carries that node's trailer. A PR merge counts only when its second parent is the head the
  plan records for that PR and the recorded review, re-read from GitHub when verify runs, is a listed approver's
  approving review of that head (the lite author's "Approved" Comment review included); verify fails closed when it
  cannot read GitHub (in another repo of a multi-repo change, through D-40's read-only App). A person merging a node
  or phase PR in the GitHub UI therefore fails the change's verify.
- **Which model a change uses (owner decisions 121, 136).** `harness plan create`, `feature start` and intake write
  `branching: "three-level"` when run with `--branching three-level`, until M20e (the orchestrator's method, its evals
  and guides) makes it their default (owner decision 136, D-51); a plan without it keeps the earlier
  model (writer nodes on Claude Code's own worktree branches merged locally by the orchestrator, one change PR, lite
  auto-merge, phase 8 before verify since D-56 and after the merge in a plan laid out before) and every reader keeps
  that model's rules for it. A change in progress (such as
  testharness2's CHG-0001) therefore finishes as it began.
- **Checks on the change PR (D-54; a change of the earlier model, without `branching`).** "The required checks
  green" is read from the PR: a failed check refuses, one still
  running is pending. A PR on which no check has reported is pending, and the refusal says why, while a check could
  still report (a workflow file on the base branch or in the change itself, or a required status check on the base,
  from classic protection or a ruleset, read with read-level calls) or while GitHub cannot be read (fail closed). When
  neither shows, `harness merge` refuses before it writes the completion mark, naming the gap and the ways out (a
  workflow that runs on `pull_request`; in lite, `github.checks: none`), unless the base's config declares
  `github.checks: none` (lite only: the regulated profile's config refuses it; changed only on the base, as
  `enforcement`). Then it merges at once, never through auto-merge, and writes `checks: none-configured` on the
  change's index entry; the evidence pack records it from the config. `--auto` hands the wait for pending checks to
  GitHub's auto-merge only where GitHub holds the merge: it is refused, saying how, when the base has no branch
  protection, requires no status check or cannot be read, a pending check is not one the base requires, or the
  repository has auto-merge off. The repository is the origin's, or the PR's own when origin is not a github.com URL.
  In regulated `harness merge` also runs gate verify's comparison of the config with GitHub (SDD 10 §8), on the
  PR's repository. After the completion mark, the refusal says what the next run needs: in regulated, a new approving
  review of the marked commit by someone other than whoever pushed it (branch protection dismisses earlier approvals
  when a commit is pushed); in lite, the checks only (lite's merge reads no review, and the register's acceptance
  follows its content).
- **Plans end at the base branch.** In single-team and platform mode a change's plan ends at merge
  into its base branch, non-prod deploy and docs. A production release is repo- or platform-level,
  never a node in a change's plan. In a three-level change phase 8's docs nodes run after the build (phase 5) and
  before verify (phase 6), on the `p8-docs` phase branch: `plan extend` makes them depend on the phase-5 nodes and the
  phase-6 nodes depend on them, so the verify reviews the docs and the repository-root files the docs node writes
  (owner decision 122), the docs ship in the change PR, and `pr-approval` and `conformance-accepted` are asked for
  after `p8-docs` has merged. Only the release-manager's phase-7 node, which writes no branch, runs after the merge (D-48);
  its delivery node (phase 5, D-57) runs before it, on `p5-build`.
  A plan without `branching` lays phase 8 out the same way since D-56 (owner decision 139 (a): after the build, before
  verify, its docs in the change PR); a plan laid out before keeps phase 8 after the merge (its phase-8 nodes are those
  no phase 6 or 7 node depends on). `harness merge` refuses while any node that runs before the merge is not complete.
- **Nodes after the merge (D-56; a change of the earlier model).** The release-manager's phase-7 node, and the phase-8 nodes
  of a plan laid out before D-56, run after the change PR merges, on `docs/<the change branch less feature/ or
  bugfix/>` cut from the base (owner decision 140). Right after a merge it makes, `harness merge` records the merge and
  moves the plan there; after an auto-merge, or for a change merged before D-56, a person or the orchestrator runs
  `harness merge --change <id>` on the base, which does the same (run again, it says the plan is there and writes
  nothing). The merge's anchor is proved, never taken on a record's word: the PR the index entry records (`links`
  `merged-pr`, else `auto-merge`; for a change merged before D-56 with neither, the one merged PR from the plan's
  branch into its base), which GitHub must show merged into the plan's base with the recorded merge commit; that
  commit on origin's base, its plan this change's, naming the PR's branch. The record: the index entry `merged` (the
  squad's WIP drops; no `feature sync` needed), `links` `merged-pr`, `merge-commit` and `branch` (the post-merge
  branch). The move: the plan's `branch` the post-merge branch, `status: active`, and an unclaimed docs-diagrams
  node's outputs set to `docs/knowledge/diagrams/` and the docs node made to depend on it (P2-8), recorded in the
  move's commit. On that branch `harness gate verify` checks the merged nodes against the anchor only (the merge proved
  them: never reviewed again, no new spec-freeze approval, no traceability rebuild; the intent's and the register's
  acceptance and the evidence stand as merged): those complete in the plan the merge commit holds are left out of every
  check, and the branch may change, against the anchor and against the base, only the post-merge nodes' outputs, their
  verdicts, the evidence records of a node that attaches evidence, and the plan; the live plan must be the plan as merged and moved, but for what a run changes (status, claim, attempts, spend); the move refuses a merge whose nodes before it were not complete; the post-merge nodes get
  every check. The last post-merge node completes the plan in its own
  commit; their PR into the base merges through `harness merge` once every node is complete. The base's copy of the
  plan is the merge mark; the live plan is the post-merge branch's: `plan status` on the base finds the one change in
  flight there (`--change` names one of several) and reports from that copy, as `feature status` and `squad status`
  do (merged, not counted in progress).
- **Release lifecycle (promotion is human).** Environments are `dev`, `test`, `staging` and `prod`.
  1. *Continuous delivery.* Every push to the integration branch deploys to `dev` and `test`
     (`harness-release.yml`, push-triggered). A change's phase-7 node does not trigger deploys: the
     release-manager node watches the run for the merge commit and records it
     (`harness evidence attach --kind deploy-record`).
  2. *Acceptance.* The product owner records `feature-acceptance` in `test`: with Jira in the lite
     profile by the "Accepted" transition (SDD 12 §3); without Jira, and in the regulated profile, by an approving
     review from a squad product owner on the release PR (step 4) for the changes it lists, read directly from the
     release PR by `harness gate verify --release` (no recorded verdict). In the regulated profile that review is given
     on the release PR of each repository the feature ships in (G8 option A), and `harness gate verify --release`
     reads each directly from its release PR's current head; `harness release record --tier prod` then copies their
     URLs into `releases/<id>.json` as a trace (owner decision 66). A review is of the release PR's head: after a
     `bugfix/*` merges into the release branch it no longer covers the head, and the product owner reviews again.
  3. *Cut.* A release approver (a person) cuts `release/<version>` from the integration branch with
     the merged and accepted features (unaccepted ones stay behind feature flags); without Jira, and in the
     regulated profile, the cut takes the merged features (in the regulated profile `harness release assemble` lists
     them with acceptance pending), the product owner's review on each repository's release PR accepts them before
     the production release, and a feature that is not accepted is flagged off or removed through a
     `bugfix/*`. From M16
     `harness-release-train.yml` runs `harness release assemble`, which lists the candidates in
     `releases/<id>.json` and an issue for the release approvers; it never cuts branches.
  4. *Release PR, opened at once.* Right after the cut the release-manager opens the release PR
     `release/<version>` → `main` with release notes, the included changes and their evidence links,
     and the accepted divergences and debt from their conformance registers (§13).
  5. *Verify.* A push to `release/*` (the cut and every merged fix) deploys to `staging`; the run's `prod` job then waits for approval. Runs on one release share `concurrency: release-<version>` with `cancel-in-progress: true`, so an older pending prod job is cancelled when a fix lands. Fixes come through `bugfix/*` branches cut from the release branch;
     their merge re-runs `staging`.
  6. *Production approval.* Approvals count per role: a person who holds both the product-owner and
     release-approver roles satisfies both with one review (lite); in regulated the approver must also
     differ from the requester. `enforcement: github`: the `prod` environment's required reviewers
     (release approvers) approve the prod job. `enforcement: harness-fallback`: an approving review
     on the release PR by a release approver; the prod job's first step runs
     `harness gate verify --release <version> --gate prod-release-approval` (SDD 10 §8).
  7. *Prod deploy, then merge.* The prod job deploys; after it succeeds a human merges the release PR
     into `main` with a merge commit (never squash, so `main` and the integration branch stay related).
  8. *Tag and publish.* On that push to `main`, a `harness-release.yml` job (`contents: write`) tags
     `v<version>` and creates the GitHub release from the release PR's notes. Agents never create
     tags or GitHub releases; a person may, in their own session (D-37 (28)).
  9. *Merge back.* The release-manager opens the PR `main` → integration branch; a human merges it with a
     merge commit.
  10. *Jira (M16).* Issues move to Released with the fix version.

  The release-manager never cuts, approves, merges or tags. Agents never merge into `release/*` from
  the integration branch, nor into `main`.
- **Release record.** Before M16 the release record is the release PR (release-level deploy records
  in its body) plus the environment approvals; from M16 also `releases/<id>.json` on
  `harness-state`. In the regulated profile a feature's acceptance there is pending until the production record:
  `harness release record --tier prod` reads the product owners' approving reviews of each repository's release PR
  head from GitHub, copies their URLs as a trace (`acceptances[]`, one `{repo, by, ref, at}` per repository, with
  `acceptance` optional until then; schema `release-record`) and refuses to record the production deploy while any
  feature lacks one (owner decision 66).
- **Release verify.** `harness gate verify --release <version>` (M10) is selected automatically by
  `harness-gates.yml` when the PR's head branch is `release/*` (SDD 08 §5). The included changes are
  the `.harness/changes/*` directories added or modified in `base...head`; in another repo of a multi-repo change,
  the changes whose link records (section 9) it adds, each read from the coordination repo (its coordination PR
  merged, which stands for its own verify; its evidence and register on the coordination repo's integration branch; its requester and,
  in lite, its Jira acceptance on the platform's `harness-state`; in the regulated profile its acceptance is the product
  owner's review on this release PR, read as below). It checks, for each
  included change, that its own `gate verify` passes, its evidence is present and
  `feature-acceptance` is recorded (Jira transition record in lite, or the product owner's review in
  step 2: in the regulated profile, an approving review by a squad product owner of this release PR's current head,
  read directly from this release PR), and that the release PR body lists the accepted divergences and debt from the included
  changes' conformance registers (§13); and `prod-release-approval` (the GitHub prod deployment approval for that ref under
  `enforcement: github`, or an approving review by a release approver on the release PR under the
  fallback). On a merge-back PR (head `main`, base the integration branch) verify checks that the
  head is the commit tagged `v<version>` with nothing after it, and passes; no change is required.
- **After finishing.** The feature branch is deleted after merge (in a multi-repo change, every repo's change branch,
  after the coordination PR merges, D-40); node and phase branches are deleted when their PRs merge, and `harness
  merge` removes the node's worktree; the change records under
  `.harness/changes/<change-id>/` and `docs/specs/<change-id>/` stay as history.
- **Abandoning a change (D-58, owner decision 152), in either branching model.** A change that turns out to be the
  wrong vehicle (allocated on the state branch, perhaps planned, never merged) ends with `harness plan abandon --reason
  <text>`, a person's own command as `harness plan reopen --reason` is (DEV-209: refused in an agent's run, in CI and
  in a Claude Code session's shell; no agent's `bashAllow` lists it; DEV-209's residual for a Copilot CLI or IDE
  session holds here too). An orchestrator that finds its change is the wrong vehicle stops and gives the person the
  command. The caller is the authenticated `gh` user (`gh api user`, as `harness approvals list` reads it; refused when
  `gh` is not logged in). The profile is the base branch's config (D-35). In the lite profile that login is recorded and
  not checked (lite needs only a `gh` login). In the regulated profile it must be a GitHub login listed among the change's squad's `techLeads` or
  `productOwners`, read from the base branch (D-35; `@org/team` and `jira:` entries do not count), or the change's
  requester (`requestedBy` equal to that login, a leading `@` ignored); anyone else is refused, naming who may and,
  when the lists hold no login, to list one. It takes
  the change of the checkout's branch, which must be the change branch whenever that branch exists locally or on
  origin. `--change <id>` serves a change whose branch exists in neither place (an entry still `queued`, a branch
  deleted by hand): it is refused while the branch exists locally or on origin, or while origin cannot be read, and
  then reads no plan and writes the state branch only.
  - **What it records, deleting nothing.** On the state branch, in one commit `chore(harness): abandon <change-id>:
    <reason>`, the index entry gets `status: abandoned` and `abandonment: {by, reason, at}` (`by` the caller's login;
    `reason` one line of 1–200 characters, newlines and control characters as spaces, an empty or longer reason
    refused; `at` the time of the write), its expired leases are dropped from `running`, and any intent record whose
    `consumedBy` is this change is released. The change branch's `.harness/changes/<change-id>/feature.json` is left as
    it is. Then the plan on the change branch gets `status: abandoned` in a state commit of its own with the same
    subject, pushed when origin has the branch (a branch origin never had stays local). The entry goes first, since
    other changes and every claim read it. An entry already `abandoned` (by this command, or when `plan create` or
    `feature start` failed after allocating) is not written again: a re-run writes only a missing plan half, with the
    first reason, and with both written it says the change is abandoned and writes nothing. There is no way back: an
    abandoned change is never resumed and its ID is never allocated again (`ids/next-change-id` only grows).
  - **Refused**, saying why and writing nothing, decided before the entry is written, on the state branch's tip the
    compare-and-swap writes (and the plan as the plan writer's fetch has it); the plan half itself refuses for nothing
    but a plan it cannot write, and a re-run that writes only the plan half checks the caller again:
    - **Merged work.** An entry `merged`, `ready-for-release` or `released` (or `merging`, once a multi-repo merge
      writes it); an entry whose `links` name a
      PR (`merged-pr`, `auto-merge`) that is merged or still has auto-merge on; or, in every repository the plan's nodes
      name (with `--change`, this one and the repositories its entry's `footprint` names), a PR from the change's branch (`feature/` or `bugfix/`, then its ID or Jira key
      and `-`) into its base that GitHub reports merged, or open with auto-merge on (the refusal says to turn it off
      first: `gh pr merge --disable-auto <n>`). GitHub is read for every PR state, and a repository with a GitHub
      remote that cannot be read, or a listing cut short, refuses. Node and phase PRs merged into the change's own
      branches are not merged work: nothing of the change reached the base.
    - **A node running under a live lease**, in the entry's `running` or the plan's `claim`, named with its run and
      the lease's end, until its run gives it back or the lease ends. This is checked once, before the entry is
      written; once the entry says `abandoned` every claim refuses, so the plan half (in the same run or a re-run) is
      written whatever claim the plan still shows.
    - **A caller who may not**, or a state branch, plan (when one is read), squad file or `gh` login it cannot read.
  - **Left for a person.** The CLI closes and deletes nothing: the change branch, the phase and node branches and node
    worktrees the plan records, its open PRs at every level, and in a multi-repo change the other repositories'
    branches, PRs and `link.json`. It lists each with the command that ends it (`gh pr close <n>`, `git worktree
    remove <path>`, `git push origin --delete <branch>`), so the person can first keep any work for another change.
    For a change from a Jira feature it also says that `harness feature start <KEY>` refuses while the branch
    `feature/<KEY>-<slug>` is on origin or in the checkout (rename it first: `git push origin
    <branch>:refs/heads/abandoned/<change-id>`, then delete it on origin, and `git branch -m <branch>
    abandoned/<change-id>` locally), and that in lite intake starts the key again while the issue sits in the squad's ready status with
    the `harness` label (move it out). The CLI writes nothing to Jira.
  - **Released.** The squad's WIP place (the entry is terminal, SDD 12 §9); the Jira key (an abandoned entry holds
    none, so a new `feature start` or intake makes a new change with a new ID once the branch is out of the way); the
    intent the change consumed, so `plan create --from-intent` can take it again; and the overlap holds other changes
    wait on (an abandoned change is not in flight, SDD 12 §5, so their next claim goes on; the command names them). A
    change that declares this one in `dependsOn` (§13) is not a reason to refuse: such a consumer cannot freeze while
    the provider's file is not on the base, and `harness freeze` already refuses it then.
  - **Afterwards** every command that writes the change's plan, state or branches, but `plan abandon`'s own re-run,
    refuses it while its entry or its plan says `abandoned`, naming the record (among them `harness plan next`,
    `claim`, `extend`, `complete`, `reopen`, `worktree`, `dispatch`, `heartbeat`, `md`, `harness pr open`, `state
    commit`, `merge`, `gate record`, `evidence build`, `run` and the slot claim's compare-and-swap; `harness feature
    sync` skips an abandoned entry, as it skips a `released` one), and `harness gate verify` fails it, so its change PR's
    required check fails; the `spec-integrity` hook no longer binds its frozen files (§7). `harness plan status` on its
    branch (reading the entry from the state branch) and `harness feature status <id or KEY>` show it `abandoned` with
    by, when and why (by Jira key, until a new change takes the key); `harness squad status`, `harness platform status`,
    `harness approvals list` and the WIP count leave it out, as they leave out every terminal entry. Its change PR stays
    open until the person closes it (residual: a person can still merge it in GitHub's web interface where the base has
    no branch protection; the failing required check is what shows it).
- The `deny-default-branch` `PreToolUse` hook denies `git commit` and `git push` on every protected
  branch (`git.protectedBranches`: `main`, the integration branch, `release/*`) and on the state branch
  (`git.stateBranch`, which only the harness CLI writes; D-37 (27)); for every caller but a person's own
  session it also denies pushing tags (D-37 (28), SDD 03 §6). In a three-level change it also holds harness agents
  to their level (D-48, owner decision 120; D-58 (1)): a `git commit` only in the worktree of a running node whose
  agent it is (or of the spec node holding a live re-freeze draft claim, D-51 (1)), on that node's branch (the
  orchestrator commits nothing with git: the change's state goes through `harness state commit` and the other CLI
  commands that write it); no `git push` by any harness agent the hooks judge, the orchestrator included; and `git
  merge`, `pull`, `rebase`, `cherry-pick`, `revert`, `am`, `reset`, `update-ref` and the forms that create, move or
  delete a branch only in such a node's own worktree on its node branch (SDD 03 §6). The harness CLI pushes every
  branch of the change but a `copilot-cloud` node's `copilot/*` branch, which the cloud agent pushes itself (§4): the
  change branch's state and the CLI's own commits (each command that writes them, `harness state commit` among them),
  the phase and node branches `harness plan claim` cuts, a node's outputs (`harness pr open`) and the base merge
  `harness merge --base` makes (the node, phase and change PRs are merged on GitHub), whether the orchestrator or a
  person runs the command. Callers that are not harness agents, a person's own session among them, keep the hook's
  other rules.
- Single-team mode uses the same model. The harness repo's own build keeps feature → `main` (D-12).

## 7. Spec freeze lifecycle

- A freeze record lists the spec files of **its change** with their hashes: `requirements.md`,
  `sdd.md`, `contracts/`, `adr/` and, when present, `intent.md` in `docs/specs/<change-id>/`. The
  chain artifacts written after the freeze — `plan.md`, `plan/` and `conformance.md` — are never
  frozen; the upstream check guards them instead (§13). In a plan with a `solution-arch` node, `harness freeze` also
  refuses while `docs/architecture/` is uncommitted or changed after the approval or the reviews, and `harness gate
  verify` (not `--release`) fails the change when a commit after its latest freeze record changes it; the record
  never lists it (§13).
- `spec-integrity` reads the freeze records in the edited file's own checkout
  (`.harness/changes/<id>/spec-freeze.json`), whichever branch it is on: the feature branch or a
  worktree off it. A record binds the files it lists (`files`, never its `inputs`) while its change's
  plan in that checkout is neither `complete` nor `abandoned`; a record it cannot read blocks every edit in that checkout by every caller but a person's own session until it is restored; a plan it cannot read leaves its record binding.
  Other changes, and later changes, have their own freezes and files.
- Changing a frozen file during the change needs a **re-freeze**: a new record with
  `supersedes` pointing at the old one, approved through the same human-gate node. Agents never edit
  a frozen file; the approval is the only manual step (D-45). The file's author writes the new version as
  a draft in `docs/proposals/<change-id>/supersede-<n>/` (not frozen; the file's path relative to the spec
  folder; whole files, never `intent.md`, never a removal: removing a frozen file, changing the intent or `dependsOn`
  is a new change), the orchestrator stamps and commits it (with the
  solution architecture amended and stamped when the draft changes `requirements.md` in a plan with a
  `solution-arch` node, which the critic then reviews again), a fresh critic reviews it on the spec node, a listed approver approves the commit that holds it, and the
  orchestrator runs `harness freeze --supersede` (`/freeze`). That command refuses unless the approval and
  the critic review each name a commit holding the draft, with no later change to it or to the frozen
  files, the spec folder's spec files are exactly the record's, the draft holds only regular files at
  spec-set paths (D-45 (4) lists the limits), and the upstreams of `requirements.md`, `sdd.md` and the solution
  architecture that name a drafted file match once it is applied; it copies the draft byte for byte into `docs/specs/<change-id>/`, removes the
  draft folder, archives the old record and commits the new one with them. The copy is the CLI's own
  write, not a tool call. A person's own fallback (no agent, no harness run; SDD 03 §6) is the same draft,
  written in their own session; the same review, approval and `harness freeze --supersede` follow (D-45 (5),
  amending D-37 (25)). `spec-integrity` still lets that session edit a frozen file in place, but such an
  edit is never re-frozen: `harness gate verify` fails the change and `harness freeze --supersede` refuses,
  each naming the draft path, until the file is restored and the change is drafted. Without a draft,
  `--supersede` re-freezes an unchanged spec only (an amended solution architecture).
- **Branches of the freeze (D-48).** In a three-level change the requirements reach the change branch through the
  `p1-requirements` PR, and the solution architecture and the spec through the `p2-spec` PR. The freeze node waits
  (its parents complete) once both phase-2 node PRs have merged into `p2-spec`, and the orchestrator opens the
  `p2-spec` PR: the approvers' approving review of its head is `spec-freeze-approval` and the phase PR's approval at
  once. The orchestrator records it (`harness gate record --human --pr <that PR>`, bound to the PR's recorded head,
  §6), `harness merge` merges the PR, and `harness freeze` writes the record on the change branch, where the approved
  commit is now the merge's second parent; the freeze checks that the spec files at the change branch's head are those
  of the approved commit. **A re-freeze (D-45)** goes through its own node and phase PRs: `harness plan reopen <spec
  node> --refreeze` cuts `<change branch>--p2-spec-s<n>` from the change branch and `<change branch>--<spec
  node>-s<n>` from it (`<n>` the draft's supersede number), adds the worktree and holds a claim for the draft run (the
  spec node stays `complete`; a draft run whose claim lapsed or was released, `harness plan release` clearing the
  claim, is taken again by `--refreeze` on the same `-s<n>` branches while they have not merged; D-51); each author (requirements-analyst, spec-author, and drawio-architect amending
  `docs/architecture/solution.md` when the plan has a `solution-arch` node) is dispatched into that worktree in turn
  (`harness plan worktree`), and a person's own fallback (D-45 (5)) writes the draft in that worktree in their own
  session; `harness pr open --node <spec node>` commits the draft folder and the amended document on the node branch
  and stamps them (D-45 (1)'s commit and stamp, now the CLI's), pushes and opens the node PR; a fresh critic reviews
  that head (the spec node's and, when stamped, the `solution-arch` node's `critic-verdict`); the node PR is approved
  and merged into `p2-spec-s<n>`; the approvers' review of the `p2-spec-s<n>` PR's head, which holds the draft, is the
  re-freeze's `spec-freeze-approval` (D-45 (3), on that PR instead of the change PR), recorded before `harness merge`
  merges it; then `harness freeze --supersede` applies the draft on the change branch as the CLI's own commit (§6). A
  re-freeze therefore takes two approvals instead of D-45's one. D-45's other rules are unchanged.
- When the change merges, its record stays as history and binds nothing further (from M05
  `harness merge` marks the plan `complete`; until then a merged change's record keeps protecting its
  own spec files).

## 8. Brownfield mode

| # | Phase | Node kind | Agents / approvers | Gate |
|---|-------|-----------|--------------------|------|
| B1 | Discover | agent | repo-cartographer | `citations`, `critic-verdict` |
| B2 | Map | agent | repo-cartographer (fan-out), dependency-analyst | `citations`, `critic-verdict` |
| B3 | Extract rules | agent | rules-extractor | `citations`, `critic-verdict` |
| B4 | SME review | human-gate | SME approvers | `sme-rule-confirmation` |
| B5 | Document as-is | agent | okf-documenter (as-is), drawio-architect, ui-reverse-engineer | `docs-valid`, `critic-verdict`; `citations` as a node gate (§3) |
| B6 | Plan migration | agent, then human-gate | migration-planner; SME approvers | `critic-verdict`; `sme-plan-approval` |
| B7 | Characterise | agent | characterisation-tester | `characterisation-green` (suite green on legacy), `critic-verdict` |
| — | then phases 1–8 for the target; the cutover node needs `equivalence` and `parallel-run-approval` (human-gate); production cutover follows the release lifecycle (§6) | | | |

Stop after B5 for documentation-only engagements (`--template docs-only`).

## 9. Multi-repo changes

A coordination repo (or the primary repo) holds `harness.workspace.yaml`
(schema: `workspace-manifest.schema.json`). When a platform exists, `platform.yaml` replaces this
manifest and the platform's `coordinationRepo` holds multi-repo plans (SDD 12 §1):

```yaml
workspace: payments
repos:
  - name: payments-api
    url: git@github.com:alokkulkarni/payments-api.git
    stacks: [java]
    provides: [contracts/payments-v2.yaml]
  - name: payments-web
    url: git@github.com:alokkulkarni/payments-web.git
    stacks: [react]
    consumes: [contracts/payments-v2.yaml]
```

- Each repository with a deployable build node has its own delivery node, its `repo` set (§3, D-57).
- The plan lives in the coordination repo; nodes carry a `repo` field. The change's record (plan, freeze, verdicts,
  evidence) is only there. Each other touched repo's branch carries one link record,
  `.harness/changes/<change-id>/link.json` (schema `change-link`: change ID, platform, coordination repo, branch and
  base branch), written by the CLI when it prepares the branch and protected like `plan.json`. It is the only
  change-record file there: a branch of that repo that adds anything else under `.harness/changes/` fails verify.
  The link is a pointer, never trusted alone: every reader checks that it names the platform's `coordinationRepo`
  (from the repo's `platform` pointer on its base branch) and a change whose plan has nodes in that repo (D-40).
- Each touched repo gets its own branch and PR with the same `change-id` label and
  cross-links (REQ-ORC-009). The branch is the plan's `branch` and the base its `baseBranch` in every repo; the base
  must exist there and be that repo's integration branch or a `release/*` branch, or the repo is refused. In phase 7,
  once the other repos' nodes are complete, `harness workspace prs` (the orchestrator) opens or updates each other
  repo's PR with the change ID as its label, a body linking the coordination PR and each other PR, and the
  coordination PR's draft state; `harness evidence build --pr <n>` records them in `pr.linked` (D-40).
- A node of another repo runs with `harness run --node <id>`: the CLI clones that repo into `.harness/repos/<repo>/`
  (git-ignored), checks out the change's branch there (cut from `baseBranch` when the remote has none, with the link
  record as its first commit), claims the node, and starts the node's agent as the main agent of a headless session in
  the node's worktree, with the change's spec folder as a second directory. `HARNESS_COORDINATION_ROOT` names the
  coordination checkout and `HARNESS_RUN_NODE` the node, so that session's `harness` commands act on the change there;
  the CLI refuses a root that is not a checkout of the platform's `coordinationRepo` on the plan's branch. It refuses a
  repo that `platform.yaml` does not list with a GitHub URL, that is not onboarded, or whose base does not fit (below).
  `harness run` runs the ready nodes of other repos this way, one at a time, between orchestrator sessions; in Actions
  `harness-run.yml` runs that loop with `claude -p` sessions for such a change; a person may run `harness run --node`
  themselves. `harness plan claim` and `harness plan dispatch` do not
  run such a node (D-40).
- **Three levels in every repo (D-48, amending D-40 (G2), (G4)).** In a three-level change a node of another repo
  works as every writer node does (§6), in that repo: its node branch `<branch>--<node-id>` (D-40's name) is cut from
  that repo's phase branch `<branch>--p<phase>-<name>`, itself cut from the repo's change branch, both pushed; the
  node's PR goes into the phase branch and the phase's PR into that repo's change branch, each merged by `harness
  merge` after its gates and a person's approving review; `harness plan complete` no longer merges the node branch
  back locally. `harness run --node <id>` cuts and pushes that repo's phase and node branches in its clone (the claim
  stays in the coordination plan, D-40 (G4)), and the node's plan file stays a state path of the coordination change
  branch, filled there in `run --node`'s first step as D-40 says; `harness pr open` and `harness merge --pr` take the
  node's repo from the plan (`--repo <name>` when a PR number alone is ambiguous) and read approvers from the
  coordination repo's squad on its base branch (D-35). The change PRs of the repos then merge as D-40 (G6) says, every
  one approved by a person in every profile. The coordination repo's plan records every repo's branches and PRs; the
  link record is unchanged.
- Releases follow provider → consumer order derived from `provides`/`consumes`
  (`harness workspace order`).
- In Actions, a GitHub App installation token scoped to the workspace repos is used;
  the default `GITHUB_TOKEN` only reaches its own repo. The coordination repo's `harness-run.yml` mints it with
  contents and pull requests write, actions write (re-running gates runs) and checks and statuses read on the change's
  repos. The `harness-gates.yml` jobs that verify a multi-repo change or a release including one, in the
  coordination repo and in each other repo, use a separate read-only App (contents and pull requests read on every
  repo of the platform), because a PR's own workflow can read its secret. Without them both fail closed with how to install the
  App; a fork's PR fails closed (D-40).

## 10. Monorepo routing

`harness detect` walks the tree and maps build markers to stacks and agents
(REQ-ORC-010). D-46 adds `go.mod` → `go`; `pyproject.toml`, `setup.py`, `requirements.txt` → `python`; `Gemfile`,
`*.gemspec` → `ruby`. They work as the existing markers do: each marker gives its directory a module of its stack (a
Rails root with a `package.json` yields a Ruby and a React module, and `plan extend --root` chooses), one entry per
marker file as today. The one exception: a `Gemfile` beside a `fastlane/` directory
(a mobile app's fastlane bundle) is not a Ruby module. The walk also skips `venv/`, `.venv/`, `.tox/`,
`__pycache__/`, `.bundle/` and `vendor/bundle/`. A `requirements.txt` that only serves tooling (documentation,
scripts) is detected as Python, so `init` enables `sdlc-backend` and `plan extend` proposes a module (residual:
`plan extend --root` names the real modules). Each package may have a nested `CLAUDE.md` / `AGENTS.md` for local rules;
stack skills declare `paths` so they load only for matching files.

## 11. Triggers

| Trigger | Executor |
|---------|----------|
| Developer runs `/sdlc-core:run` (Claude Code) or selects the `orchestrator` agent (Copilot) | interactive |
| Issue labelled `harness:run` | `claude-code-headless` (Action) |
| `@claude` comment on an issue or PR | `claude-code-headless` |
| `harness plan dispatch --executor copilot-cloud` | Copilot cloud agent via REST API |
| `workflow_dispatch` / schedule (e.g. nightly incremental reverse engineering) | headless |
| Feature intake workflow in the platform repo (SDD 12 §3) | headless, squad service identity |

Headless runs never start on PRs from forks or from actors without write access
(REQ-SEC-002).

## 12. Squads and concurrent features

Rosters, role slots, WIP limits, footprints and overlap rules across features and squads are
in [SDD 12](12-squads-and-features.md). Plans carry `squad` and `jiraKey`;
`harness plan validate` rejects agents outside the squad's roster and the platform's shared
teams.

## 13. Artifact chain and conformance (D-30, ADR-0015)

Each stage of a change ends with a committed file that the next stage reads. The chain is the audit
trail: who asked for what, what the agents produced from it, who accepted it, and where the result
differs from the request. Acceptance is always recorded **outside** the accepted file (an acceptance
record, the freeze record, verdicts, PR reviews), so accepted bytes never change.

| # | Artifact | Written by | Accepted by | Next |
|---|----------|------------|-------------|------|
| 1 | `intent/<slug>.md`, then `docs/specs/<change-id>/intent.md` (optional) | the originator; requirements-analyst in intent mode from M5 | `intent-accepted` (squad product owner, on the intent PR) | `harness plan create --from-intent` |
| 2 | `clarifications.md` | orchestrator | `clarified` | requirements |
| 3 | `requirements.md`, `sdd.md`, `contracts/`, `adr/` | requirements-analyst, spec-author | `critic-verdict`; `spec-freeze-approval` | `harness plan extend` |
| 3a | `docs/architecture/solution.md` and its views (written by the first change, amended by each later one, between `requirements.md` and `sdd.md`) | drawio-architect | `critic-verdict` (brownfield: also `citations`); `spec-freeze-approval`, which binds it without freezing it | spec |
| 4 | `plan.md` (index) and `plan/<node-id>.md` | orchestrator (`harness plan md`); each coder fills its node's file | `harness plan complete` checks; `critic-verdict` | build nodes |
| 5 | diff, tests, run records | QA agents, coders | `tests-red-first`, `critic-verdict` | verify |
| 6 | verdicts, `traceability.json` | critic, validator, security-reviewer | `security`, `validator`, `critic-verdict` | register |
| 7 | `conformance.json` and `conformance.md` | validator, through `harness conformance build` | `conformance-accepted` (on the change PR) | merge, release notes |
| 8 | evidence pack, PR | orchestrator | `pr-approval` (regulated), `harness merge` | non-prod deploy, phase 8 |

### Intent (REQ-ORC-012)

Intents live in the product repo in single-team mode and in the platform's coordination repo in platform mode,
where `squad` names any squad the platform lists; a Jira feature needs no intent (SDD 12 §3). An intent moves to
another squad only before acceptance (SDD 12 §9, D-39).

1. `harness intent new --title <t>` cuts `intent/<slug>` from the up-to-date integration branch and
   writes `intent/<slug>.md` from the template: problem, who has it, outcome wanted, out of scope,
   how success is observed, `squad` (default `default`) and `traceId` (minted here, so the accepted hash covers it,
   and taken by the change, SDD 10 §9.2). From M5 requirements-analyst, in intent
   mode, runs the session with the originator and fills it in the originator's words.
2. The originator opens a PR from `intent/<slug>` to the integration branch that changes only
   `intent/`. A squad product owner approves it (comments do not count; in the regulated profile the
   approver is not the PR author). A person merges it; agents never merge intent PRs.
3. `harness intent accept <file> --ref <review-url>` checks that the review is `APPROVED`, by a listed
   product owner, on the PR that added the file, and that the file's blob at the review's
   `commit_id` has the same SHA-256 as the file on the integration branch. It writes the acceptance
   record `intents/<slug>.json` on `harness-state`: `{path, sha256, reviewedCommit, ref, approver,
   consumedBy: null}`.
4. `harness plan create --from-intent <file>` refuses an intent without an acceptance record, whose
   file no longer matches the recorded hash, or that is already consumed. It moves the file to
   `docs/specs/<change-id>/intent.md` on the new feature branch (a rename; the bytes stay the same),
   records `intent: {path, sha256, acceptanceRef}` in the plan, and sets `consumedBy` to the change
   ID, so one intent makes one change.
5. `harness intent list` shows each intent as `proposed` (no record), `accepted` or `consumed`.
6. `harness gate verify` re-checks `intent-accepted` for a plan with an `intent`: the file's hash
   equals the plan's and the record's, and the review is re-read from GitHub. A plan with
   `intent: null` has no `intent-accepted` gate.

### Solution architecture (REQ-AGT-010, D-44)

A product repository has one solution architecture document, `docs/architecture/solution.md`, describing the
application and its infrastructure. drawio-architect, as the solution architect, writes it right after the
requirements and before the spec of every change with a design phase: the first change writes it, each later change
amends it. The spec follows it, and the spec freeze approval covers requirements, architecture and spec together.

- **Template.** `template.md` in the `solution-architecture` skill's folder, following this repository's own SDD
  structure (SDD.md §2–§8) and the AWS Well-Architected Framework. Fixed sections: 1 context and scope; 2 quality
  goals, principles and non-functional requirements; 3 containers and components; 4 integrations, contracts and key
  flows; 5 data and storage; 6 deployment and infrastructure (environments `dev`, `test`, `staging` and `prod` (§6),
  network, runtime, scaling, cost drivers); 7 Well-Architected, one subsection per pillar (operational excellence with
  observability, security with identity, secrets and trust boundaries, reliability, performance efficiency, cost
  optimisation, sustainability), each with its design choices, risks and how they are met; 8 decisions (an index of
  the ADRs); 9 risks and open questions; 10 improvement opportunities; 11 changes (per change, what it added, changed
  and removed). A section that does not apply says so in one line. A claim about existing code cites it; assumptions
  are marked.
- **Distributed first.** Clear service boundaries, stateless services, independent deployability, asynchronous
  integration where it suits, failure isolation and observability across services. A non-distributed choice (a
  modular monolith, a single deployable) is marked in section 8 and needs an ADR saying why (scale, team size, cost),
  which spec-author writes in the change's `adr/`.
- **Views.** At least C4 context, C4 container and deployment, plus the other SDD 07 §6 views the document needs,
  made with the draw.io tooling only: `docs/architecture/drawio/<name>.drawio`, committed editable, exported with
  `harness docs diagram export` to `docs/architecture/png/` and `pdf/`, the PNGs embedded in the document (SDD 07 §2,
  §6). Views the change needs beyond the document's go to `docs/knowledge/diagrams/<change-id>/`, with their own
  export manifest. drawio-architect runs `harness docs diagram lint` and fixes every finding before export, and
  `harness plan complete` refuses its node while a `.drawio` under the node's outputs that is uncommitted or differs
  from the merge-base with the base branch fails the lint (SDD 07 §6); the
  critic also judges readability.
- **The node.** Every command that writes the phase 0–2 nodes (`harness plan create`, `harness feature start <KEY>`,
  `harness feature intake`; a later rebuild keeps the recorded node set) adds the phase 2 agent node `solution-arch`
  when, at the base branch's tip, the base is not `release/*`, the template has a phase 3 (not `smoke` or
  `docs-only`), `sdlc-design` is enabled and drawio-architect is in the squad's roster or the platform's shared teams;
  when only the plugin or the roster entry is missing it says so in one line with the fix (`harness init` with the plan's
  `--mode`/`--template`, merged through a PR, SDD 09 §4; in platform mode the squad file's roster line). The node is numbered after the freeze
  node, so the existing front nodes keep their IDs. Its parents are the spec node's others (`requirements`; in
  brownfield also `migration-plan`); its inputs add `intent.md` when present and, in brownfield,
  `docs/knowledge/as-is/`. The spec node depends on it. Phase 3's former `design-arch` node is folded into it; phase 3
  keeps `design-ux`, whose screens detail the architecture and do not drive it.
- **Brownfield.** In a plan whose `mode` is `brownfield`, `migration` or `upgrade` the node first writes or refreshes
  the as-is architecture from the existing `docs/architecture/`, the code graph (`code-intel`, `harness re` outputs,
  SDD 05) and the existing diagrams, every claim cited, and carries `citations` as a node gate (§3). It then writes the
  to-be as a marked delta: what the change adds, changes and removes is marked in the text and in the views (the
  legend's new, changed and removed styles) and listed in section 11 with its reason. Every amendment, in any mode,
  is marked the same way (the marks show the current change's delta only); existing design is never rewritten without
  being listed.
- **Improvement opportunities.** When the document existed before the change, section 10 lists improvements found in
  the existing design (performance, cost, reliability, security, simplicity): what, where (cited) and why, the effect
  on each Well-Architected pillar, effort, risk, and whether it is in this change's scope. They are proposals (ADR
  candidates or follow-up intents), never applied without approval; one in scope enters only through the change's
  requirements and the freeze.
- **Reviews.** The node's `critic-verdict` checks the sections, every pillar, the distributed principle and its ADR
  markers, and that section 11 lists every change to existing content. The spec node's `critic-verdict` checks that
  `sdd.md`, `contracts/` and `adr/` add no container, integration, store, deployment element, security boundary or
  observability element the document does not show, and that each marked non-distributed choice has its ADR. The
  freeze node follows the spec node, so `spec-freeze-approval` is given on a commit holding requirements,
  architecture and spec. The architecture is bound, not frozen: `harness freeze` refuses while anything under
  `docs/architecture/` is uncommitted or changed after the approval's reviewed commit, the `solution-arch` review or
  the spec node's review; and, except under `--release`, `harness gate verify` fails a change with a commit after its
  latest freeze record that changes `docs/architecture/` against every parent (git's TREESAME rule: a clean merge of
  the base does not count, a conflict resolved in the merge does). Such an amendment needs a re-freeze: a new
  `spec-freeze-approval` and `harness freeze --supersede`. In phase 6 the critic reads the PR delta
  against the document: a built change the document does not show is a departure from the frozen spec, found and
  fixed as any other phase-6 finding. Phase 8 does not change the document (`docs-diagrams` writes
  `docs/knowledge/diagrams/`). In the regulated profile `pr-approval` also covers the document.
- **Formats.** The markdown file is the source. `harness docs render docs/architecture/solution.md --pdf --docx`
  (no other file) renders it with pandoc, the PNGs embedded, the PDF printed by the image's Playwright Chromium
  (SDD 08 §1), into `evidence/solution-architecture/solution-<12 hex>.pdf` and `.docx` (the hex from the SHA-256 over
  the markdown and the PNGs it embeds), replacing the change's earlier pair, recorded in `attachments[]` (kind
  `solution-architecture`, SDD 10 §2, which `harness evidence attach` refuses); never committed under `docs/`. The
  orchestrator runs it when `solution-arch` passes its review; a person who edits the document runs it too. Except
  under `--release`, `harness gate verify` fails a change whose head differs from its merge-base under
  `docs/architecture/` without a PDF and DOCX named with the head's render hash.
- **Concurrent changes.** `docs/architecture/` holds only the solution architecture and its views and is left out of
  footprints, like a change's own chain files (SDD 12 §5). A change that merges the up-to-date base resolves a
  conflict in the document in that merge (a person); the critic reviews the result, and after the freeze it needs a
  re-freeze (Reviews). When two changes both start before the document exists, then while the base has a commit
  touching `docs/architecture/` that the head does not contain, `harness plan complete` refuses the `solution-arch`
  node that created the document and every `harness gate verify` but `--release` fails that change: merge the
  up-to-date base and amend instead.
- **Platform mode.** The document is in the repository that holds the change's plan. A multi-repo change amends the
  coordination repository's document only.
- **Versions.** It is never frozen and no other artifact names it as an upstream. Its versions are its git history,
  its frontmatter (`stage: solution-architecture`; `changeId` is the change that last wrote it) and section 11.

### Chain metadata (REQ-GOV-010)

In product repos the chain artifacts carry YAML frontmatter (schema `artifact-frontmatter`):
`stage`, `changeId` (`null` for an intent; it stays `null` after consumption, because the move keeps
the bytes and the plan links the intent instead), `authors` (GitHub logins; agent sessions, §5, for
agents in a change; for an intent, which has no change and so no agent session, the drafting agent's
ID as `{agent}`) and `upstream` (`[{path, sha256}]`, paths in the same repo). There is no
status or acceptance field in the frontmatter. Upstreams per artifact:

| Artifact | `upstream` |
|----------|------------|
| `intent.md` | none |
| `requirements.md` | `intent.md`, when the change has one |
| `sdd.md` | `requirements.md` |
| `docs/architecture/solution.md` | the writing change's `intent.md` (when present) and `requirements.md` |
| `plan.md`, `plan/<node-id>.md` | `requirements.md`, `sdd.md` |
| `conformance.md` | `requirements.md`, `intent.md` (when present), `plan.md` and every `plan/<node-id>.md`, `.harness/changes/<change-id>/traceability.json` |

**Stamping.** `harness chain stamp <file>` writes `stage`, `changeId`, `authors` (from the node's run
records) and the `upstream` hashes from the table. `intent new`, `plan md` and `conformance build`
stamp their own files; for `requirements.md`, `sdd.md` and `docs/architecture/solution.md`, whose authors have no
shell for it, the orchestrator runs `harness chain stamp` when the author node finishes and before it invokes the
reviewers (§5), so the critic reviews the stamped file and the freeze hashes the stamped spec files. A re-freeze
draft's `requirements.md` and `sdd.md` (§7) are stamped in the draft folder with the `upstream` they will have once
applied (the spec folder's paths, hashed from the draft's file when it has one), so the freeze copies them unchanged;
while the draft holds a `requirements.md`, the stamp of `docs/architecture/solution.md` hashes that one. `harness chain
stamp` never writes a file the change's current freeze record lists (D-45 (5)).

`harness gate verify` fails when any chain artifact's `upstream` hash no longer matches the file it
names, so a changed plan or new traceability means the register must be rebuilt. Spec files carry
their frontmatter from before the freeze and are guarded by it (§7); acceptance of each artifact is
read from where its gate records it. This repository's own design documents are not chain
artifacts: they are frozen as `HARNESS-SPEC-*`.

**Cross-squad dependencies.** An intent or `requirements.md` that depends on another squad's change
lists it in frontmatter `dependsOn: [{changeId, repo, path}]`. `harness freeze` resolves each entry on
the provider repo's integration branch, refuses while the file is not there (the provider's change
has not merged), and records its hash in the freeze's `inputs`. Later provider changes do not break
the consumer's `spec-integrity`; adopting a new provider version is a re-freeze of the consumer. Overlaps stay under
footprints and `cross-squad-approval` (SDD 12 §5).

### Implementation plan (REQ-ORC-013)

After `harness plan extend`, `harness plan md` writes `docs/specs/<change-id>/plan.md`, an index
of the build nodes, and one `plan/<node-id>.md` per build node with four sections: **Files** (paths
the node will change), **Order**, **Risks** and **Proof** (tests and gates that will show it works),
plus an empty **Departures** section. Re-running it after `plan extend` adds and removes node files
and never touches text a coder wrote. Each node writes only its own plan file, so parallel nodes do
not overlap on it; plan files are excluded from footprints (SDD 12 §5).

`harness plan complete <node>` refuses a build node:
- whose plan file has an empty Files, Order, Risks or Proof section;
- whose first commit touching a file outside `docs/specs/` precedes the commit that filled its plan
  file (for a node of another repo, section 9: whose plan file is not filled and committed on the coordination
  branch; the plan file stays in the coordination repo, and `harness run --node` fills it in a first step in which the
  node's worktree may not change, commits it, and only then starts the node's code step);
- with an unrecorded **departure**: a file the node changed that Files does not list, or a listed
  file the node did not change, without a line naming it under Departures.

**A build node's commits (D-32)** are the commits after its first claim commit that the base branch does
not have, merge commits aside, each against its parent; a commit whose `Harness-Node: <node-id>` trailers
name build nodes of the plan but not this one is theirs, and one naming this node and another counts for
both. Coders and their QA agents end every commit with the trailer, so build nodes can share a branch; an
untagged commit, or one whose trailer names no build node of the plan, counts for every build node.
Paths under `.harness/` are ignored. For a node of another repo (section 9) the window is read in that repo: the
commits of its node branch after the branch's fork point from the feature branch there, and after merge-back the
second-parent ranges of its merge commits; merge commits aside, each against its parent, trailers read the same way.
`harness plan complete` reads them in the node's worktree and, when the node passes, merges its branch into that
repo's feature branch without fast-forward (D-40). In a three-level change (D-48, §6) the window of every writer node,
in any repo, is read the same way from its node branch: the commits after the branch's fork point from its phase
branch, and after its PR merged the second-parent range of that merge commit; `plan complete` merges nothing, and
`harness merge` merges the node's PR.

In phases 5 and 6 the critic's plan pass judges the reasons given under Departures as part of its
`critic-verdict`. A `smoke` plan has no build nodes, so its `plan.md` lists none.

### Conformance and divergence register (REQ-GOV-009)

A plan without a phase 6 validator node (`docs-only`) has no register and no `conformance-accepted`
gate. On its phase 6 node the validator pipes its judgement to `harness conformance build` as JSON on
stdin, one row per requirement and acceptance criterion of the frozen `requirements.md`, and one row per
change-level divergence (D-52: one that concerns the whole change, not one requirement):

| Field | Content |
|-------|---------|
| `requirement` | `REQ-…` or acceptance criterion ID; a change-level divergence: `CHANGE/<slug>` (unique, lower-case words joined by hyphens), always `diverged` (D-52) |
| `status` | `met`, `inspected` (D-50: verified by reading code or config where no automated test is possible), `partial`, `diverged`, `deferred` or `dropped` |
| `evidence` | test IDs from `traceability.json`, code locations, verdict references; an `inspected` row: `{kind: "inspection", cite: "<file>:L<a>-L<b>", reviewer}`, the reviewer being the validator run that built the register (a person's own register: the person) |
| `divergence` | what differs from the intent, the requirements or the plan, and why (required unless `met` or `inspected`) |
| `debt` | `type` (`tech`, `feature`, `test`, `doc`, `security`), `severity`, `owner`, `due` (required unless `met` or `inspected`) |
| `projects` | on a `diverged` row only: the test projects (Playwright's) the change does not count, so their failures never fail a `met` row (D-49); `harness conformance build` takes them on a `CHANGE/<slug>` row, the one way to record a project not run (D-52) |

The command rejects input that lacks a row for any requirement or acceptance criterion, marks a row
`met` whose evidence does not resolve to passing tests in `traceability.json` for every acceptance
criterion it covers (`harness trace build --results <report>` records each test's result from the
test reports of the change's head; for a test run in projects, each project's outcome: a failure in a
project `tests.requiredProjects` names (by default every project it ran in), less those a `diverged`
row names, fails the test, a required project it did not run in gives no result; D-49), an `inspected` row whose
citation does not resolve at HEAD, or omits divergence or debt on a row that is neither `met` nor `inspected`. It writes
`.harness/changes/<change-id>/conformance.json` (schema `conformance-register`) and renders
`docs/specs/<change-id>/conformance.md` from it, the change-level rows in their own section; both are the validator
node's outputs, and the orchestrator commits both with the node's other records. `harness conformance verify` repeats these checks, checks that `conformance.md` is the
rendering of `conformance.json`, and runs as part of `harness gate verify`.

**`conformance-accepted`** is checked by `harness gate verify` and `harness merge` on the change PR,
with no plan node and no recorded verdict (like `feature-acceptance`):
- it passes when `conformance verify` passes and every row is `met`; an `inspected` row needs the acceptance below, as
  a divergence does (D-50);
- otherwise it needs approving reviews on the change PR, given on a commit whose `conformance.json`
  has the same content hash as the head's (D-55: the SHA-256 of its JSON with keys sorted, no whitespace and
  `generatedAt` left out, so a rebuild with the same rows and upstream keeps the acceptance): in the lite profile from one squad product owner; in the regulated profile
  from one product owner and one tech lead, two different people, neither the requester (the tech
  lead's review may also count as `pr-approval`).

`harness evidence build --pr` records the register's content hash and the accepting reviews in the evidence
pack's `conformance` section (`{registerSha256, acceptedBy: [{login, role, ref, commit}]}`). The release PR
lists the accepted divergences and their debt for every change it includes, and
`harness gate verify --release` checks the list against the changes' registers (§6, SDD 12 §6).
