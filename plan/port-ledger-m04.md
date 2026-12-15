# M04 port ledger

Every sdlc-harness `21adf8c` CLI test case that M04 draws on, and where it is ported here (CLAUDE.md rule 11).
A case is **ported** (the test that carries it), **later in M04** (the PR of the M04 order in `plan/build-plan.md`
that ports it), **later milestone** (and why), or **open** (waiting for the owner to place it). Each M04 PR adds the
upstream files it draws on. Upstream paths are under `packages/cli/test/`; ours are under `backend/`.

M04 PRs, in order: 1 git, state branch, change IDs, the `.harness/` write rule; 2 plan checks, create, validate,
next, status; 3 leases, complete, reopen, extend, plan md, abandon; 4 verdicts, gate record, freeze, re-freeze,
clarifications; 5 gate verify and evidence; 6 audit chain, memory audit log, run records; 7 three-level branching;
8 `sdlc init` and `merge_request`.

Departures in PR 1, for the owner to accept (all stricter, renamed or deferred):

- "run harness init" reads "run sdlc init".
- The change counter must be a plain positive integer (upstream's `parseInt` took `"3x"` as 3 and `"01"` as 1), and
  it is read with the safe git options, as upstream's `stateFile` reads other state files.
- State writes (fetch, push, update-ref) run none of the repository's hooks, no fsmonitor, no alternate-refs command
  and no pack program from its config (config-defined hooks included), and drop an inherited `GIT_DIR` and its family; upstream did none of this. The
  person's own credential helper, SSH command and signing still apply (D-50). SDD §6.6 goes further for the worker.
- A state branch name git would not take as a branch is refused at the library (upstream checked it at config load).
- With origin present but without the state branch, a write says "run sdlc init" (upstream: git's fetch error).
- After 8 rejected attempts the error keeps git's last reason.
- Safe reads set `GIT_NO_LAZY_FETCH=1`, as D-47 does for `code-intel`; git before 2.44 ignores it.
- `allocateChangeId`'s `consume` (intent acceptance) is not ported: intents are M13 (carried REQ-ORC-012).

Not yet carried, with the PR that carries it: upstream's 8 MiB bound on a safe read (`safeGit`'s output buffer in
`base.ts`, not `blobsAt`'s 1 MiB a file, as this line said before PR 2c) comes with `base.ts`'s port in PR 5; commits
carry the git identity until the PR whose requirement names another (REQ-STA-003); a counter file that is absent,
unreadable or not UTF-8 reports "not a positive integer" rather than git's message. (Done in PR 2b: `plan_create`
checks the feature record against `sdlc_core`'s feature model before it allocates, REQ-STA-001.)

## edges.test.ts

| Line | Case | Status |
|------|------|--------|
| 12 | leaves no temporary index files behind, whatever the process cwd | ported: `sdlc_state/tests/test_state_branch.py` (init step by `ensure_state_branch`) |
| 24 | a second clone tracks develop and harness-state from origin and writes nothing | state part ported: `test_state_branch.py`; `develop` and `written` later in M04 (PR 8) |
| 40 | pushes an existing local harness-state once a remote is added | ported: `test_state_branch.py` |
| 50 | allocates without a remote by compare-and-swap of the local ref | ported: `test_state_branch.py` |
| 64 | refuses to allocate without a state branch or with a broken counter | ported: `test_state_branch.py` |
| 89 | init rejects an invalid existing config and a first run without approvers | later in M04 (PR 8) |
| 98 | init accepts several people per gate and refuses a malformed --approvers | later in M04 (PR 8) |
| 114 | plan create refuses without init, and without the platform file | ported: `sdlc_state/tests/test_plan_create.py` |
| 126 | plan create reports a git failure (unreachable origin) as refused | ported: `sdlc_state/tests/test_plan_create.py` |
| 136 | plan create refuses an unknown base branch and a template without approvers | ported: `sdlc_state/tests/test_plan_create.py` |
| 155 | slugs titles to at most 40 characters and never empty | ported: `sdlc_state/tests/test_templates.py` |
| 163 | prints help with exit 0 and rejects unknown commands and options with exit 2 | later in M04 (PR 8, the `sdlc` command) |
| 170 | detect copes with broken package.json files and broken links | open: `detect` is not in D-51's command list |

## review.test.ts

| Line | Case | Status |
|------|------|--------|
| 30 | checks approvers and templates before allocating an ID | ported: `sdlc_state/tests/test_plan_create.py` |
| 54 | refuses an invalid squad file before allocating | ported: `sdlc_state/tests/test_plan_create.py` |
| 64 | rolls back when the branch cannot be cut: record abandoned, branch removed | ported: `sdlc_state/tests/test_plan_create.py` (`abandon_change`, D-52) |
| 83 | refuses hostile refs from config (three cases) | ported: `sdlc_state/tests/test_plan_create.py` |
| 97 | refuses a --base or --integration-branch that is not a branch name | --base half ported: `sdlc_state/tests/test_plan_create.py`; --integration-branch (init's option) later in M04 (PR 8) |
| 118 | brownfield DAG: every input is an output of a node it depends on | ported: `sdlc_state/tests/test_templates.py` |
| 125 | brownfield DAG: B6 depends on every B5 node | ported: `sdlc_state/tests/test_templates.py` |
| 133 | strips credentials from the origin URL before writing platform.yaml | later in M04 (PR 8) |
| 149 | cuts from the up-to-date base even when another clone advanced it | ported: `sdlc_state/tests/test_plan_create.py` |
| 159 | init works in a single-branch clone (fetches harness-state by refspec) | state part ported: `test_state_branch.py`; init output later in M04 (PR 8) |
| 171 | --json errors are JSON with ok false and the exit code | later in M04 (PR 8, the `sdlc` command) |
| 179 | init rejects unknown approver keys and warns on conflicting options | later in M04 (PR 8) |
| 190 | a successful push is never retried, so no change ID is burnt | ported: `test_state_branch.py` |
| 200 | detect does not count native android/ios folders of React Native or Flutter | open: `detect` is not in D-51's command list |
| 212 | the retry after a rejected push is deterministic | ported: `test_state_branch.py` |
| 230 | dist/index.js runs the CLI when it is the entry module | later in M04 (PR 8, as the `sdlc` entry point) |

## plan-create.test.ts

| Line | Case | Status |
|------|------|--------|
| 32 | allocates CHG-0001, cuts the feature branch from develop, writes a valid greenfield plan | ported: `sdlc_state/tests/test_plan_create.py` (two-level until PR 7) |
| 98 | feature start --title is the same as plan create --title | later milestone: M06, the `feature_start` typed tool (D-51, command map) |
| 108 | two clones allocating at the same time get different IDs | ported: `test_state_branch.py` (threads in place of `Promise.all`) |
| 123 | refuses to start from main, by --base or by an integration branch set to main | ported: `sdlc_state/tests/test_plan_create.py` |
| 143 | init refuses main as the integration branch | later in M04 (PR 8) |
| 150 | cuts a fix from a release branch when asked | ported: `sdlc_state/tests/test_plan_create.py` |
| 169 | refuses with uncommitted changes to tracked files | ported: `sdlc_state/tests/test_plan_create.py` |
| 177 | brownfield: phase 0, B1–B7 in order with the SME review before migration nodes | ported: `sdlc_state/tests/test_plan_create.py` |
| 241 | template cases (`it.each`) | ported: `sdlc_state/tests/test_plan_create.py` (parametrized) |
| 307 | --template smoke keeps the --mode value and has a freeze | ported: `sdlc_state/tests/test_plan_create.py` |
| 326 | rejects an unknown template and one that needs brownfield on greenfield | ported: `sdlc_state/tests/test_plan_create.py` |
| 336 | copies the regulated profile; the regulated requester is GITHUB_ACTOR | ported: `sdlc_state/tests/test_plan_create.py` |
| 371 | stores the request's path as the clarify node's input | ported: `sdlc_state/tests/test_plan_create.py`; the `feature start` half in M06 |
| 383 | refuses a request path that leaves the repository through a linked parent | ported: `sdlc_state/tests/test_plan_create.py` |
| 397 | refuses a request that is not a committed file on the base | ported: `sdlc_state/tests/test_plan_create.py` |
| 463 | brownfield plans: no branching by default (`it.each`) | later in M04 (PR 7) |
| 481 | brownfield plans with branching (`it.each`) | later in M04 (PR 7) |
| 506 | a greenfield plan is three-level | later in M04 (PR 7) |

## platform.test.ts

The loader is called on the single team's files (`.harness/platform.yaml`, `.harness/squads/`): `platform validate`
and `squad validate` are not in D-51's command list, and platform mode (`HARNESS_PLATFORM_REPO`) comes with squads in
M13 (owner, 2026-12-15). Ported cases are in `sdlc_state/tests/test_platform.py`.

| Line | Case | Status |
|------|------|--------|
| 39 | the sample-platform fixture passes, and each of its squads | later milestone: M13 (platform mode) |
| 171 | squad validate reports that squad's problems, including those it shares with another squad | later milestone: M13 (across squads) |
| 184 | refuses a squad the platform does not list, and invalid YAML | partly ported: the loader's refusals (`usable_squad`, the YAML problems); `squad validate`'s exit-2 message is M13's |
| 199 | refuses a squad path that leaves the repository | ported (single-team: "leaves .harness/", as upstream) |
| 207 | without HARNESS_PLATFORM_REPO a root platform.yaml is not read: the single team's file is | ported (the hint is init's alone) |
| 229 | refuses a regulated squad whose product owners or tech leads are only jira: accounts | ported |
| 252 | refuses jira:-only SMEs and release approvers; the profile may come from the config | ported |
| 270 | a checkout config whose profile cannot be read is judged as regulated (fail closed) | ported |
| 299 | takes jira: entries beside a GitHub login | ported |
| 312 | lite is unchanged: jira:-only owners and release approvers stay valid | ported (CODEOWNERS rendering is M13's) |
| 329 | single team: platform validate checks .harness/platform.yaml and squad default after init | ported (on init's files) |
| 350 | covers: one path pattern covers another, segment by segment | later milestone: M13 (path ownership across squads) |
| 372 | covers does polynomial work | later milestone: M13 |

## platform-malformed.test.ts

| Line | Case | Status |
|------|------|--------|
| 16 | a platform file that is not a mapping, or too big, is a problem, and no squad is read | ported: `test_platform.py` |
| 31 | odd squad entries and squad shapes are each reported, never thrown | ported: `test_platform.py` |
| 70 | squad validate refuses an invalid platform file, and a squad not named in it | later milestone: M13 (`squad validate`) |

## squad.test.ts

| Line | Case | Status |
|------|------|--------|
| 113 | accepts the default squad harness init writes | ported: `test_platform.py` (through `load_squad`) |
| 120 | rejects a broken squad with the path of each error | ported: `test_platform.py` (parametrized, through `load_squad`) |
| 146–563 | squad status and approvals list | later milestone: not in D-51's command list (squads M13, approvals with gates) |

## solution-arch.test.ts

The cases on when `plan create` adds the solution-arch node (SDD 02 §13). The file's other cases (chain stamp,
footprints, freeze, `plan complete`, docs render) are placed by the PRs that port those commands.

| Line | Case | Status |
|------|------|--------|
| 68 | left out with a notice when sdlc-design is not enabled on the base; the notice names the fix | ported: `test_plan_create.py` (the text output's `notice:` line is the `sdlc` command's, PR 8) |
| 88 | left out with a notice when drawio-architect is not in the squad's roster on the base | ported: `test_plan_create.py` |
| 101 | decided at the base branch's tip, not in the checkout | ported: `test_plan_create.py` |
| 116 | never added on a release branch, nor with smoke, and says nothing there | ported: `test_plan_create.py` |
| 150 | decides from the four facts, and names the platform's squad file for a missing roster entry | ported: `test_templates.py`; the platform squad file's fix is M13's |
| 172 | reads the change's intent when it has one, and the as-is bundle in brownfield | ported: `test_templates.py`; the intent input is M13's |
| 471 | plan create refuses a base without `.harness/config.yaml` when the node depends on it | ported: `test_plan_create.py` |

## plan-roster.test.ts

`plan create`'s halves came with PR 2b; `plan validate`'s roster and approver checks with PR 2c, in
`test_plan_roster.py`.

| Line | Case | Status |
|------|------|--------|
| 49 | a created plan passes | ported: `test_plan_roster.py` |
| 55 | rejects an agent outside the squad's roster; the platform's shared release team is allowed | ported: `test_plan_roster.py` |
| 75 | reads the roster from the base branch, never the change branch (D-35) | ported: `test_plan_roster.py` |
| 94 | rejects a spec-freeze approver who is not a product owner or tech lead of the squad | ported: `test_plan_roster.py` |
| 104 | regulated: plan create leaves the requester out of the spec freeze, and validate rejects them there | ported: create half `test_plan_create.py`, validate half `test_plan_roster.py` |
| 121 | regulated: a requester who is the only owner leaves no approver, and plan create refuses | ported: `test_plan_create.py` |
| 143 | regulated: a gate whose only approvers besides the requester are jira: accounts is rejected | ported: `test_plan_roster.py` |
| 164 | regulated: jira: owners beside GitHub logins are contacts: the plan passes | ported: `test_plan_roster.py` |
| 173 | regulated: plan create refuses jira:-only product owners (the checkout's profile) | ported: `test_plan_create.py` |
| 204 | regulated: plan validate refuses once the base's squad lists jira:-only product owners (the base's profile) | ported: `test_plan_roster.py` |
| 238 | lite: a jira:-only approver list is not judged | ported: `test_plan_roster.py` |
| 251 | a change whose plan names another squad than its record is rejected | ported: `test_plan_roster.py` |

## gates-rereview.test.ts

| Line | Case | Status |
|------|------|--------|
| 201 | the requester is a GitHub login: adds the @, compares case-insensitively, regulated refuses one that is not a login | plan create half ported: `test_plan_create.py`; "cannot approve" later in M04 (PR 4, gate record) |

## init-plugins.test.ts

| Line | Case | Status |
|------|------|--------|
| 479 | `sdlc init` with the plan's --mode and --template, merged through a reviewed PR (`initFlags`, `initFix`) | ported: `test_templates.py` |
| 490 | in a platform: the squad file's roster line (`roleOf`, `rosterLineFix`) | later milestone: M13 (platform mode) |

## re-drifts.test.ts

| Line | Case | Status |
|------|------|--------|
| 119 | RE-1: B6 writes migration-planner's declared outputs; the brownfield spec node reads the target-spec inputs | ported: `test_templates.py` |

## mcp.test.ts

| Line | Case | Status |
|------|------|--------|
| 526 | repoFile refuses an unset, outside, missing, linked-out, non-file or oversized path | ported: `test_platform.py` (`repo_file` is in `platform.py` here) |

## base-safe.test.ts

| Line | Case | Status |
|------|------|--------|
| 15 | blobsAt reads several files in one batch, leaving out missing, oversized and non-file paths | later milestone: with `stateRecords`, its first caller (`feature start`, M06, or squads, M13) (owner, 2026-12-15) |
| 36 | an inherited GIT_DIR does not send the read to another repository | ported: `test_state_branch.py` |
| 46 | the platform's fetch runs none of the repository's hooks | ported on `base_ref`, the reader PR 2c's governance uses (upstream's `baseRef`; `branchCommit` itself comes with its callers, `governedPlatform` and `spend.ts`): `test_governance_anchors.py` |
| 61 | without a remote the local branch is read; a missing one refuses | ported on `base_ref` (as 46): `test_governance_anchors.py` |

## governance-units.test.ts

| Line | Case | Status |
|------|------|--------|
| 9 | requesterGap: names what cannot be compared, and nothing when it can | later in M04 (PR 5) |
| 23 | regulated: jira: owners are contacts; a Jira requester is never comparable | later in M04 (PR 5) |
| 37 | baseCommit refuses an option-like or unknown base; safeGitPaths fails when git does | later in M04 (PR 5, with `gate verify --base`) |

## governance.test.ts

Upstream reaches most anchors through `harness gate record` (PR 4), `gate verify` (PR 5) or `harness merge` (PR 8);
PR 2c tests each one on `governance()`, which those commands share, in `test_governance_anchors.py`. The command halves come
with the commands.

| Line | Case | Status |
|------|------|--------|
| 51 | reads the squad's owners from the base branch and the requester from the state branch | ported |
| 65 | refuses a base branch without approvers, with an invalid platform or squad file, or a squad path out of .harness | ported (on `squad_at`) |
| 103 | maps each human gate to its owners and fails closed on any other gate | ported |
| 161 | refuses a plan.json that moves its base to a branch listing the change's own approver | governance half ported; the gate record half later in M04 (PR 4) |
| 179 | refuses a change that edits the git block of its own .harness/config.yaml | governance half ported; gate record later in M04 (PR 4) |
| 190 | refuses when the plan's base is not the PR's base (GITHUB_BASE_REF) | governance half ported; gate record later in M04 (PR 4) |
| 204 | regulated: reads the requester from origin's state branch even when this checkout lacks it | governance half ported (the requester read); "cannot approve" later in M04 (PR 4) |
| 217 | regulated: a login without @ is the same person as with it | later in M04 (PR 4, gate record) |
| 233 | a change based on a release branch takes its owners from the integration branch | governance half ported (owners from develop); the approvals later in M04 (PR 4) |
| 273 | refuses when origin no longer has the base branch | governance half ported; gate record later in M04 (PR 4) |
| 281 | the PR's base is the anchor: a change that also forges its state branch is refused once the base is known | governance half ported; gate record later in M04 (PR 4) |
| 325 | regulated: a state record without a requester refuses rather than trust the change's feature.json | governance half ported; gate record later in M04 (PR 4) |
| 341 | every known PR base must agree: a PR the change picked never hides CI's GITHUB_BASE_REF | later in M04 (PR 8, with `merge --pr`'s PR base) |
| 362 | gate verify and merge refuse a change that switches its own profile from regulated to lite | governance half ported; gate verify later in M04 (PR 5), merge (PR 8) |
| 378 | refuses a change whose plan.json alone claims another profile | governance half ported; gate record later in M04 (PR 4) |
| 388 | refuses a change that switches its own github.enforcement | governance half ported; gate record later in M04 (PR 4) |
| 410 | a plan.json without a profile is not lite: the requester still cannot approve under a regulated base | governance half ported; gate record later in M04 (PR 4) |

Beyond upstream's cases (added from the PR 2c reviews): a base config that is missing, not YAML or not UTF-8, and a
state record that is not JSON or not UTF-8, refuse; a change that switches its own github.checks refuses; a key the
base sets to null and the change leaves out is a change, as upstream's JSON comparison found.

## plan-dag.test.ts

PR 2c's cases are in `test_plan_dag.py`. Node states upstream sets with `plan claim`, `plan extend` and
`plan complete` are written into plan.json there; the command halves come with the commands. The printed lines
(exit codes, "nothing ready", the status table) come with `sdlc` in PR 8 (D-51).

| Line | Case | Status |
|------|------|--------|
| 91 | passes on a created plan and reports rule violations with exit 1 | ported (the exit code with `sdlc`, PR 8) |
| 105 | finds the active change from the branch, or from --change | ported on `plan_status`; its `harness run --change` half later milestone (runs, M06) |
| 159 | next returns only nodes whose parents are complete | ported |
| 164 | claim writes a lease and commits; a live lease cannot be taken, a stale one can | later in M04 (PR 3) |
| 211 | a build node's claim refuses when its diff cannot be computed (a shallow clone) | later in M04 (PR 3) |
| 227 | claim creates its outputs' directories, inside the repo only | later in M04 (PR 3) |
| 248 | refuses to claim a node whose parents are not complete | later in M04 (PR 3) |
| 255 | complete needs a passing verdict for every gate; each failing review counts, then the node blocks | later in M04 (PR 3) |
| 280 | complete passes with passing verdicts, drops the claim and unlocks the next node | later in M04 (PR 3) |
| 294 | complete commits the node's outputs with its verdicts, inside the repo only | later in M04 (PR 3) |
| 311 | a verdict for another change, node or gate does not count | later in M04 (PR 3) |
| 335 | in a worktree-agent-* branch, HARNESS_CHANGE_ID names the change | later milestone: runs (M06) (owner, 2026-12-15) |
| 360 | plan extend refuses before the freeze | later in M04 (PR 3) |
| 367 | extend adds design, test-first, build, verify, release and docs nodes behind the freeze | later in M04 (PR 3) |
| 434 | extend puts each stack's test and build outputs under the root harness detect finds | later in M04 (PR 3) |
| 453 | extend ends a change's plan at merge, non-prod deploy and docs: no production node | later in M04 (PR 3) |
| 471 | regulated extend adds the pr-approval human gate before release | later in M04 (PR 3) |
| 481 | smoke extends with phases 6 and 7 only | later in M04 (PR 3) |
| 492 | next never offers a phase 3+ node while specFreeze is null | ported (a phase-3 node written into the plan; `plan extend` in PR 3) |
| 506 | plan status summarises nodes by status | counts ported (N01 set running in the plan; claim in PR 3); the text line with `sdlc` (PR 8) |
| 517 | a detached HEAD, a write from another branch, an invalid plan and an approval by PR without --human | detached HEAD and invalid plan ported; the write later in M04 (PR 3); `--pr` without `--human` (PR 4) |

Beyond upstream's cases: a build node waits for every phase-4 node (upstream's `phase4Waits`, its DEV-118, had no case
of its own); a plan.json that is not UTF-8 or not an object is "invalid", and other changes' unreadable plans are
skipped; outside a repository there is no active change.

## plan-dag-edges.test.ts

| Line | Case | Status |
|------|------|--------|
| 68 | laterNodes: mobile stacks get mobile-qa and their coders | later in M04 (PR 3, extend) |
| 85 | without QA agents, coders depend on design; without design, on the freeze | later in M04 (PR 3) |
| 112 | stack roots: the repository root, several modules of a stack, no guessed directory | later in M04 (PR 3) |
| 137 | a root module of each stack: its conventional source and test directories | later in M04 (PR 3) |
| 155 | rootOutput names an output that is the repository itself | later in M04 (PR 3) |
| 160 | brownfield continues the numbering after B1–B7 and phases 1–2 | later in M04 (PR 3) |
| 165 | refuses a plan without a freeze node (docs-only) | later in M04 (PR 3) |
| 182 | unknown node or change is invalid usage (exit 2) | change half ported (`UsageError`); the node half with claim (PR 3) |
| 188 | complete refuses a node that is not running | later in M04 (PR 3) |
| 195 | reports unreadable, schema-invalid and misdirected verdicts | later in M04 (PR 3) |
| 229 | the same run may renew its own lease | later in M04 (PR 3) |
| 237 | a claim without --run-id gets a generated one | later in M04 (PR 3) |
| 243 | next says so when nothing is ready | ported (no nodes; "nothing ready" with `sdlc`, PR 8) |

## plan-dag-review.test.ts

| Line | Case | Status |
|------|------|--------|
| 74 | refuses claim/complete/extend from another branch, even with --change; read-only works | later in M04 (PR 3) |
| 86 | commits only the plan and verdicts, never other staged work | later in M04 (PR 3) |
| 97 | two clones claiming the same node: exactly one wins | later in M04 (PR 3) |
| 114 | publishes the feature branch on the first plan write | later in M04 (PR 3) |
| 122 | a missing verdict refuses without spending an attempt | later in M04 (PR 3) |
| 130 | a failing verdict counts once, is archived, and its findings are shown | later in M04 (PR 3) |
| 157 | a parent without a passing verdict keeps its child out of next | later in M04 (PR 4, `readiness` with verdicts) |
| 168 | a claim's lease is 15 minutes | later in M04 (PR 3) |
| 191 | claim refuses a human-gate node and an executor the node is not pinned to | later in M04 (PR 3) |
| 212 | extend follows SDD 02 §1 | later in M04 (PR 3) |
| 237 | refuses a plan whose changeId does not match its directory, or that is invalid | ported |
| 247 | a failed commit leaves the plan as it was | later in M04 (PR 3) |
| 256 | blocked and complete nodes are never offered or claimable | next half ported; claim later in M04 (PR 3) |

## Other files' cases of the functions PR 2c ports

| File:line | Case | Status |
|-----------|------|--------|
| feature-jira 324 | passes as created, and rejects an agent outside squad accounts' roster | later milestone: M13 (platform mode, `rosterLineFix`) |
| feature-jira 799 | plan validate fails a regulated plan whose requester is a Jira account while its approvers are GitHub logins | later in M04 (PR 5, with `requesterGap`) |
| lease-expired 40 | plan next names it with the run whose lease expired; claim takes it over | later in M04 (PR 3) |
| lease-expired 130 | nextNodes takes the clock: ready from the moment the lease ends, not before | later in M04 (PR 3) |
| branches 205 | plan validate rejects a three-level writer node without isolation worktree | later in M04 (PR 7) |

## core plan.test.ts (`packages/core/test/`)

The plan DAG checks of carried core `plan.ts`, in `sdlc_core/plan.py` (the shared core, as upstream). All 20 cases
are ported in `backend/sdlc_core/tests/test_plan.py`, with names abridged from upstream's titles (the table keeps
them whole). Upstream's
`requiredGates(gates, node)` is `node_required_gates(gates, phase)` here, since `sdlc_core.gates.required_gates` already
names the profile's gates (D-53).

| Line | Case | Status |
|------|------|--------|
| 18 | the example plan validates | ported |
| 22 | detects a cycle | ported |
| 30 | rejects an unknown agent | ported |
| 37 | rejects a dependency on a missing node | ported |
| 43 | rejects duplicate node IDs | ported |
| 49 | skips the agent check when no agent list is given | ported |
| 58 | the example plan passes the full rules | ported |
| 62 | rejects an agent node that misses one of its agent's gates | ported |
| 73 | filters gates by phase: citations only on brownfield nodes, characterisation-green only on B7 | ported |
| 97 | allows extra node gates | ported |
| 103 | rejects a human-gate node without approvers | ported |
| 109 | rejects a phase 3+ node that does not depend on the freeze node, and what depends only on it | ported |
| 118 | a plan without a freeze node (docs-only) has no freeze rule, even with phase 3+ nodes | ported |
| 127 | never requires equivalence: the cutover node's author adds it as an extra gate (M12) | ported |
| 195 | accepts a cutover with equivalence behind the parallel-run approval | ported |
| 199 | rejects a cutover without equivalence, or not behind the parallel-run approval | ported |
| 206 | asks nothing of a plan that is not a migration | ported |
| 224 | tells writer nodes from state-only nodes and human gates | ported |
| 243 | a three-level plan validates with isolation worktree on its writer nodes, and not without | ported |
| 253 | the schema takes phases[], the change pr, node branch and pr, and awaiting-merge | ported |

Departures in PR 2a, for the owner to accept (both stricter):

- An output under `.harness/changes/<change-id>/` with a `.` or `..` segment or a backslash is outside the change's
  state, so its node is a writer (fails closed, rule 21); upstream tests the prefix alone. Case: "an output that climbs
  out of the change's state is a writer's".
- The cycle search keeps its own stack, so a deep plan (2,000 chained nodes) gives issues, not a `RecursionError`.
  Case: "a deep dependency chain is checked without running out of stack".

Kept as upstream, for the owner: the freeze node is the first node carrying `spec-freeze-approval`, of either kind, so
an agent node that carries it satisfies the freeze rule (a person alone records the gate, which comes with gate record
in PR 4); and the writer-isolation message names the first output outside the state, which may be the register.

Departures in PR 2b, for the owner to accept (renamed, stricter or deferred):

- Messages name `sdlc`, not `harness`, where the command is in D-51's list or is `init`; where the command does not
  exist here (doctor, squad validate, platform validate, intent accept, squad status, feature start) the message stays
  and its "run harness X" hint is dropped (owner, 2026-12-15). Decisions upstream cites as "D-26" or "D-35" read
  "(carried D-26)" and "(carried D-35)".
- `plan create`'s branch switch and its plan commit run none of the repository's hooks (the hardened `git()` of
  PR 1); upstream's ran them.
- The squad load is single-team only: `.harness/platform.yaml` and the squad files it lists, each checked against its
  schema, and each squad file's own checks. Platform mode and the checks across squads (path ownership, repositories,
  Jira projects) are M13's (owner, 2026-12-15).
- Not carried here: `--from-intent`, `consume` and `--squad` (intents and squads, M13); `feature start` (M06);
  `--branching` and the three-level greenfield plan (PR 7), so a greenfield plan is two-level until then.
- The gateway-bypass refusal of the regulated profile is the harness-config schema's (it already refuses BYPASS
  access there), not a separate check in `plan create`.
- The cases onboard by writing the files sdlc-harness's `harness init` wrote at `21adf8c` (a probe of its built CLI),
  since `sdlc init` is PR 8; review 83's marker file is written under the test's temporary folder.
- A platform or squad file that is not UTF-8 is a problem ("is not UTF-8 text"), from the checkout and from a commit;
  Node decoded it leniently. Odd `sharedTeams` and `mcpScope` shapes are reported by the schema, never raised, as
  upstream's optional chaining did.
- Beyond upstream's cases: the rollback after a successful switch (the plan write fails) is tested, and the base's
  config without a readable profile governing its squad as regulated (upstream's loader at a commit) has its own case.
- A squad file that parses to a scalar or a list is "not in .harness/platform.yaml" here; upstream kept the parsed
  value and said "<file> is invalid". Both refuse before allocating; a missing, empty or unparseable file reads the
  same as upstream.

Departures in PR 2c, for the owner to accept (renamed, stricter or deferred):

- `plan validate`, `next` and `status` return values (`PlanCheck`, `PlanNext`, `PlanStatus`); `sdlc plan validate`
  and `sdlc plan status` print them in PR 8 (D-51). `plan next` is a library function only, as D-51 lists no
  `sdlc plan next`.
- The active change is the plan whose branch is the current branch, or `--change`. Not carried yet: a node worktree's
  `<branch>--<suffix>`, a linked worktree's main checkout and the views of a merged change on its base (carried D-56), all
  PR 7; a run's HARNESS_CHANGE_ID (M06) (owner, 2026-12-15).
- `next` and `status` read plan.json as it is. A lease that expired makes a node ready in PR 3; a node a verdict or a
  re-freeze reopened reads as pending in PR 4; phase waits are PR 7's (owner, 2026-12-15).
- `governance()` carries what plan validate reads. Not carried yet: the PR base `merge --pr` passes (PR 8), release
  verify's exception for GITHUB_BASE_REF (with release verify), cross-squad approvers (M13), `reverseEngineering`
  (M11) and the squad's monthly budget (M13).
- `requesterGap` stays in PR 5 (owner, 2026-12-15), so until then a regulated plan that lists a team or an email as
  an approver of spec-freeze-approval or pr-approval, or whose requester is a `jira:` account, passes
  `plan validate`, where upstream reports that approver ≠ requester cannot be checked. The gate still passes only by a GitHub review by a listed login (gate record, PR 4).
- The approver how-to drops upstream's clauses for cross-squad-approval and prod-release-approval: those gates have
  no modelled owners here, so the message never names them. Messages cite "(carried D-35)", "(carried owner decision
  59)" and "(carried SDD 10 §5)".
- Stricter: plan.json is read with `sdlc_core`'s JSON loader, so a file that is not UTF-8, or has duplicate keys or
  `NaN`, is "invalid: not JSON" (Node decoded it leniently and kept the last duplicate). A state file that is not
  UTF-8 reads as absent (so governance refuses "cannot read …'s record"), and a checkout config that is not UTF-8 is
  "invalid". `switch_hint` checks the state branch's name before it reads, and gives the plain hint on any failure, as
  upstream. Without a remote, `base_ref` refuses a local branch that does not exist (base-safe 61's rule, which
  upstream's `baseRef` left to the read that followed it).
- `plan_create`'s `same_login` and `platform`'s `is_login` are shared, not copied, and the tests' scratch repository
  moved to `tests/scratch.py`.

