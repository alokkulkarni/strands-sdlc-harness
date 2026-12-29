# M04 port ledger

Every sdlc-harness `21adf8c` CLI test case that M04 draws on, and where it is ported here (CLAUDE.md rule 11).
A case is **ported** (the test that carries it), **later in M04** (the PR of the M04 order in `plan/build-plan.md`
that ports it), **later milestone** (and why), or **open** (waiting for the owner to place it). Each M04 PR adds the
upstream files it draws on. Upstream paths are under `packages/cli/test/`; ours are under `backend/`.

M04 PRs, in order: 1 git, state branch, change IDs, the `.harness/` write rule; 2 plan checks, create, validate,
next, status; 3 leases, complete, reopen, extend, plan md, abandon; 4 verdicts, gate record, freeze, re-freeze,
clarifications; 5a gate verify, 5b evidence (the evidence pack, docs render's record and check), 5c trace build; 6a audit chain and memory audit log, 6b run records; 7a three-level plan model, claim, phase waits, awaiting-merge and
the write lock, 7b three-level reopen (`-r<k>`, `--conflict`, `--refreeze`), node history and the draft run's release, 7c gate record on node and phase PRs, the `branching` check and the state library's own commit of a three-level
change's state (plan md's files, evidence attach's copy, gate record's verdict); 8 `sdlc init` and
`merge_request`.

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
`base.ts`, not `blobsAt`'s 1 MiB a file, as this line said before PR 2c) is carried (`git.MAX_SAFE_READ`); commits
carry the git identity until the PR whose requirement names another (REQ-STA-003); a counter file that is absent,
unreadable or not UTF-8 reports "not a positive integer" rather than git's message. (Done in PR 2b: `plan_create`
checks the feature record against `sdlc_core`'s feature model before it allocates, REQ-STA-001.)

## edges.test.ts

| Line | Case | Status |
|------|------|--------|
| 12 | leaves no temporary index files behind, whatever the process cwd | ported: `sdlc_state/tests/test_state_branch.py` (init step by `ensure_state_branch`) |
| 24 | a second clone tracks develop and harness-state from origin and writes nothing | state part ported: `test_state_branch.py`; `develop` and `written` ported (PR 8a: `sdlc_state/tests/test_init.py`, `sdlc_cli/tests/test_cli.py`) |
| 40 | pushes an existing local harness-state once a remote is added | ported: `test_state_branch.py` |
| 50 | allocates without a remote by compare-and-swap of the local ref | ported: `test_state_branch.py` |
| 64 | refuses to allocate without a state branch or with a broken counter | ported: `test_state_branch.py` |
| 89 | init rejects an invalid existing config and a first run without approvers | ported (PR 8a: `sdlc_state/tests/test_init.py`, `sdlc_cli/tests/test_cli.py`; the first run without `--plugins`, see PR 8a) |
| 98 | init accepts several people per gate and refuses a malformed --approvers | ported (PR 8a: `sdlc_state/tests/test_init.py`, `sdlc_cli/tests/test_cli.py`) |
| 114 | plan create refuses without init, and without the platform file | ported: `sdlc_state/tests/test_plan_create.py` |
| 126 | plan create reports a git failure (unreachable origin) as refused | ported: `sdlc_state/tests/test_plan_create.py` |
| 136 | plan create refuses an unknown base branch and a template without approvers | ported: `sdlc_state/tests/test_plan_create.py` |
| 155 | slugs titles to at most 40 characters and never empty | ported: `sdlc_state/tests/test_templates.py` |
| 163 | prints help with exit 0 and rejects unknown commands and options with exit 2 | ported (PR 8a: `sdlc_cli/tests/test_cli.py`) |
| 170 | detect copes with broken package.json files and broken links | ported as the module finder library (`test_detect.py`; no `sdlc detect` command, owner 2026-12-16) |

## review.test.ts

| Line | Case | Status |
|------|------|--------|
| 30 | checks approvers and templates before allocating an ID | ported: `sdlc_state/tests/test_plan_create.py` |
| 54 | refuses an invalid squad file before allocating | ported: `sdlc_state/tests/test_plan_create.py` |
| 64 | rolls back when the branch cannot be cut: record abandoned, branch removed | ported: `sdlc_state/tests/test_plan_create.py` (`abandon_change`, D-52) |
| 83 | refuses hostile refs from config (three cases) | ported: `sdlc_state/tests/test_plan_create.py` |
| 97 | refuses a --base or --integration-branch that is not a branch name | --base half ported: `sdlc_state/tests/test_plan_create.py`; --integration-branch (init's option) ported (PR 8a: `sdlc_state/tests/test_init.py`, `sdlc_cli/tests/test_cli.py`) |
| 118 | brownfield DAG: every input is an output of a node it depends on | ported: `sdlc_state/tests/test_templates.py` |
| 125 | brownfield DAG: B6 depends on every B5 node | ported: `sdlc_state/tests/test_templates.py` |
| 133 | strips credentials from the origin URL before writing platform.yaml | ported (PR 8a: `sdlc_state/tests/test_init.py`, with D-49's GitHub reads faked) |
| 149 | cuts from the up-to-date base even when another clone advanced it | ported: `sdlc_state/tests/test_plan_create.py` |
| 159 | init works in a single-branch clone (fetches harness-state by refspec) | state part ported: `test_state_branch.py`; init output ported (PR 8a: `sdlc_state/tests/test_init.py`, `sdlc_cli/tests/test_cli.py`) |
| 171 | --json errors are JSON with ok false and the exit code | ported (PR 8a: `sdlc_cli/tests/test_cli.py`, on `plan validate`: `plan create` is no command, D-51) |
| 179 | init rejects unknown approver keys and warns on conflicting options | ported (PR 8a: `sdlc_state/tests/test_init.py`, `sdlc_cli/tests/test_cli.py`) |
| 190 | a successful push is never retried, so no change ID is burnt | ported: `test_state_branch.py` |
| 200 | detect does not count native android/ios folders of React Native or Flutter | ported as the module finder library (`test_detect.py`) |
| 212 | the retry after a rejected push is deterministic | ported: `test_state_branch.py` |
| 230 | dist/index.js runs the CLI when it is the entry module | ported as the `sdlc` console script and `python -m sdlc_cli` (PR 8a: `sdlc_cli/tests/test_cli.py`) |

## plan-create.test.ts

| Line | Case | Status |
|------|------|--------|
| 32 | allocates CHG-0001, cuts the feature branch from develop, writes a valid greenfield plan | ported: `sdlc_state/tests/test_plan_create.py` (two-level unless asked, PR 7a; the greenfield default PR 8) |
| 98 | feature start --title is the same as plan create --title | later milestone: M06, the `feature_start` typed tool (D-51, command map) |
| 108 | two clones allocating at the same time get different IDs | ported: `test_state_branch.py` (threads in place of `Promise.all`) |
| 123 | refuses to start from main, by --base or by an integration branch set to main | ported: `sdlc_state/tests/test_plan_create.py` |
| 143 | init refuses main as the integration branch | ported (PR 8a: `sdlc_state/tests/test_init.py`, `sdlc_cli/tests/test_cli.py`) |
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
| 463 | brownfield plans: no branching by default (`it.each`) | ported (`test_plan_create.py`, PR 7a) |
| 481 | brownfield plans with branching (`it.each`) | ported as a refusal (`test_plan_create.py`, PR 7a) |
| 506 | a greenfield plan is three-level | ported with `branching` (`test_plan_create.py`, PR 7a); the default PR 8 |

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
| 201 | the requester is a GitHub login: adds the @, compares case-insensitively, regulated refuses one that is not a login | plan create half ported: `test_plan_create.py`; "cannot approve" ported (PR 4, `test_gate_approvals.py`) |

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
| 9 | requesterGap: names what cannot be compared, and nothing when it can | ported (`test_governance_anchors.py`) |
| 23 | regulated: jira: owners are contacts; a Jira requester is never comparable | ported (`test_governance_anchors.py`) |
| 37 | baseCommit refuses an option-like or unknown base; safeGitPaths fails when git does | later milestone: upstream's gate verify has no `--base`; `baseCommit` serves `models`, `mcp`, `login` and the squad check's `--base` (D-39), and comes with the first of those (owner question, PR 5a) |

## governance.test.ts

Upstream reaches most anchors through `harness gate record` (PR 4), `gate verify` (PR 5a) or `harness merge` (PR 8);
PR 2c tests each one on `governance()`, which those commands share, in `test_governance_anchors.py`. The command halves come
with the commands.

| Line | Case | Status |
|------|------|--------|
| 51 | reads the squad's owners from the base branch and the requester from the state branch | ported |
| 65 | refuses a base branch without approvers, with an invalid platform or squad file, or a squad path out of .harness | ported (on `squad_at`) |
| 103 | maps each human gate to its owners and fails closed on any other gate | ported |
| 161 | refuses a plan.json that moves its base to a branch listing the change's own approver | ported: governance and gate record halves (PR 4, `test_governance_anchors.py`) |
| 179 | refuses a change that edits the git block of its own .harness/config.yaml | ported: governance and gate record halves (PR 4, `test_governance_anchors.py`) |
| 190 | refuses when the plan's base is not the PR's base (GITHUB_BASE_REF) | ported: governance and gate record halves (PR 4, `test_governance_anchors.py`) |
| 204 | regulated: reads the requester from origin's state branch even when this checkout lacks it | ported: the requester read and "cannot approve" (PR 4, `test_governance_anchors.py`) |
| 217 | regulated: a login without @ is the same person as with it | ported (gate record) (PR 4, `test_governance_anchors.py`) |
| 233 | a change based on a release branch takes its owners from the integration branch | ported: owners from develop and the approvals (PR 4, `test_governance_anchors.py`) |
| 273 | refuses when origin no longer has the base branch | ported: governance and gate record halves (PR 4, `test_governance_anchors.py`) |
| 281 | the PR's base is the anchor: a change that also forges its state branch is refused once the base is known | ported: governance and gate record halves (PR 4, `test_governance_anchors.py`) |
| 325 | regulated: a state record without a requester refuses rather than trust the change's feature.json | ported: governance and gate record halves (PR 4, `test_governance_anchors.py`) |
| 341 | every known PR base must agree: a PR the change picked never hides CI's GITHUB_BASE_REF | later in M04 (PR 8, with `merge --pr`'s PR base) |
| 362 | gate verify and merge refuse a change that switches its own profile from regulated to lite | governance and gate verify halves ported (`test_governance_anchors.py`); merge (PR 8) |
| 378 | refuses a change whose plan.json alone claims another profile | ported: governance and gate record halves (PR 4, `test_governance_anchors.py`) |
| 388 | refuses a change that switches its own github.enforcement | ported: governance and gate record halves (PR 4, `test_governance_anchors.py`) |
| 410 | a plan.json without a profile is not lite: the requester still cannot approve under a regulated base | ported: governance and gate record halves (PR 4, `test_governance_anchors.py`) |

Beyond upstream's cases (added from the PR 2c reviews): a base config that is missing, not YAML or not UTF-8, and a
state record that is not JSON or not UTF-8, refuse; a change that switches its own github.checks refuses; a key the
base sets to null and the change leaves out is a change, as upstream's JSON comparison found.

## plan-dag.test.ts

PR 2c's cases are in `test_plan_dag.py`. Node states upstream sets with `plan claim`, `plan extend` and
`plan complete` are written into plan.json there; the command halves come with the commands. The printed lines
(exit codes, "nothing ready", the status table) come with `sdlc` in PR 8 (D-51).

| Line | Case | Status |
|------|------|--------|
| 91 | passes on a created plan and reports rule violations with exit 1 | ported (the exit code with `sdlc`: PR 8a, `sdlc_cli/tests/test_cli.py`) |
| 105 | finds the active change from the branch, or from --change | ported on `plan_status`; its `harness run --change` half later milestone (runs, M06) |
| 159 | next returns only nodes whose parents are complete | ported |
| 164 | claim writes a lease and commits; a live lease cannot be taken, a stale one can | ported (`test_plan_claim.py`; the lease on harness-state later milestone: M13, owner 2026-12-15) |
| 211 | a build node's claim refuses when its diff cannot be computed (a shallow clone) | later milestone: M13 (the footprint and overlaps, owner 2026-12-15) |
| 227 | claim creates its outputs' directories, inside the repo only | ported (`test_plan_claim.py`) |
| 248 | refuses to claim a node whose parents are not complete | ported (`test_plan_claim.py`) |
| 255 | complete needs a passing verdict for every gate; each failing review counts, then the node blocks | ported (`test_plan_complete.py`) |
| 280 | complete passes with passing verdicts, drops the claim and unlocks the next node | ported (`test_plan_complete.py`) |
| 294 | complete commits the node's outputs with its verdicts, inside the repo only | ported (`test_plan_complete.py`) |
| 311 | a verdict for another change, node or gate does not count | ported (`test_plan_complete.py`) |
| 335 | in a worktree-agent-* branch, HARNESS_CHANGE_ID names the change | later milestone: runs (M06) (owner, 2026-12-15) |
| 360 | plan extend refuses before the freeze | ported (`test_plan_extend.py`) |
| 367 | extend adds design, test-first, build, verify, release and docs nodes behind the freeze | ported (`test_plan_extend.py`); its `afterMerge` assertions with the post-merge rules (PR 8) |
| 434 | extend puts each stack's test and build outputs under the root harness detect finds | ported (`test_plan_extend.py`) |
| 453 | extend ends a change's plan at merge, non-prod deploy and docs: no production node | ported (`test_plan_extend.py`) |
| 471 | regulated extend adds the pr-approval human gate before release | ported (`test_plan_extend.py`) |
| 481 | smoke extends with phases 6 and 7 only | ported (`test_plan_extend.py`) |
| 492 | next never offers a phase 3+ node while specFreeze is null | ported (`test_plan_extend.py`, with plan extend) |
| 506 | plan status summarises nodes by status | counts ported (claim, PR 3); the text line with `sdlc` (PR 8a, `sdlc_cli/tests/test_cli.py`) |
| 517 | a detached HEAD, a write from another branch, an invalid plan and an approval by PR without --human | detached HEAD and invalid plan ported; the write from another branch ported (`test_plan_claim.py`, `test_plan_extend.py`); `--pr` without `--human` ported (PR 4, `test_gate_approvals.py`) |

Beyond upstream's cases: a build node waits for every phase-4 node (upstream's `phase4Waits`, its DEV-118, had no case
of its own); a plan.json that is not UTF-8 or not an object is "invalid", and other changes' unreadable plans are
skipped; outside a repository there is no active change.

## plan-dag-edges.test.ts

| Line | Case | Status |
|------|------|--------|
| 68 | laterNodes: mobile stacks get mobile-qa and their coders | ported (`test_plan_extend.py`) |
| 85 | without QA agents, coders depend on design; without design, on the freeze | ported (`test_plan_extend.py`) |
| 112 | stack roots: the repository root, several modules of a stack, no guessed directory | ported (`test_plan_extend.py`) |
| 137 | a root module of each stack: its conventional source and test directories | ported (`test_plan_extend.py`) |
| 155 | rootOutput names an output that is the repository itself | ported (`test_plan_extend.py`) |
| 160 | brownfield continues the numbering after B1–B7 and phases 1–2 | ported (`test_plan_extend.py`) |
| 165 | refuses a plan without a freeze node (docs-only) | ported (`test_plan_extend.py`) |
| 182 | unknown node or change is invalid usage (exit 2) | ported (`UsageError`; the node half in `test_plan_claim.py`) |
| 188 | complete refuses a node that is not running | ported (`test_plan_complete.py`) |
| 195 | reports unreadable, schema-invalid and misdirected verdicts | ported (`test_plan_complete.py`) |
| 229 | the same run may renew its own lease | ported (`test_plan_claim.py`) |
| 237 | a claim without --run-id gets a generated one | ported (`test_plan_claim.py`) |
| 243 | next says so when nothing is ready | ported (no nodes); "nothing ready" not carried: D-51 has no `sdlc plan next` (PR 8a) |

## plan-dag-review.test.ts

| Line | Case | Status |
|------|------|--------|
| 74 | refuses claim/complete/extend from another branch, even with --change; read-only works | ported (claim in `test_plan_claim.py`; the plan write refuses every write from another branch) |
| 86 | commits only the plan and verdicts, never other staged work | ported (`test_plan_claim.py`) |
| 97 | two clones claiming the same node: exactly one wins | ported (`test_plan_claim.py`) |
| 114 | publishes the feature branch on the first plan write | ported (`test_plan_claim.py`) |
| 122 | a missing verdict refuses without spending an attempt | ported (`test_plan_complete.py`) |
| 130 | a failing verdict counts once, is archived, and its findings are shown | ported (`test_plan_complete.py`) |
| 157 | a parent without a passing verdict keeps its child out of next | ported (`test_readiness.py`) |
| 168 | a claim's lease is 15 minutes | ported (`test_plan_claim.py`) |
| 191 | claim refuses a human-gate node and an executor the node is not pinned to | ported (`test_plan_claim.py`) |
| 212 | extend follows SDD 02 §1 | ported (`test_plan_extend.py`) |
| 237 | refuses a plan whose changeId does not match its directory, or that is invalid | ported |
| 247 | a failed commit leaves the plan as it was | ported (`test_plan_claim.py`; a failing `pre-commit` hook cannot fail it here, since the plan write runs no hooks, so a held index lock does) |
| 256 | blocked and complete nodes are never offered or claimable | ported (next in `test_plan_dag.py`, claim in `test_plan_claim.py`) |

## Other files' cases of the functions PR 2c ports

| File:line | Case | Status |
|-----------|------|--------|
| feature-jira 324 | passes as created, and rejects an agent outside squad accounts' roster | later milestone: M13 (platform mode, `rosterLineFix`) |
| feature-jira 799 | plan validate fails a regulated plan whose requester is a Jira account while its approvers are GitHub logins | ported at the library level (`test_governance_anchors.py`: the requester edited on the state branch; `feature start` is M13's) |
| lease-expired 40 | plan next names it with the run whose lease expired; claim takes it over | ported (`test_plan_claim.py`) |
| lease-expired 130 | nextNodes takes the clock: ready from the moment the lease ends, not before | ported (`test_plan_claim.py`) |
| branches 205 | plan validate rejects a three-level writer node without isolation worktree | ported (`test_branches.py`, PR 7a) |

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
  the three-level greenfield plan by default (PR 8); `branching` takes it from PR 7a.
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
  `<branch>--<suffix>` and a linked worktree's main checkout (the worker's worktrees, M07), and the views of a merged
  change on its base (carried D-56, PR 8 with merge_request); a run's HARNESS_CHANGE_ID (M06) (owner, 2026-12-15).
- `next` and `status` read plan.json as it is. A lease that expired makes a node ready in PR 3; a node a verdict or a
  re-freeze reopened reads as pending in PR 4; phase waits came in PR 7a (owner, 2026-12-15).
- `governance()` carries what plan validate reads. Not carried yet: the PR base `merge --pr` passes (PR 8), release
  verify's exception for GITHUB_BASE_REF (with release verify), cross-squad approvers (M13), `reverseEngineering`
  (M11) and the squad's monthly budget (M13).
- `requester_gap` (PR 5a, owner, 2026-12-15): plan validate fails a regulated approver of spec-freeze-approval or
  pr-approval it cannot compare with the requester (a team, an email, or a `jira:` requester), as upstream does.
  `requesterCheck`, its use in `feature start` and intake, is M13's.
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


# PR 3: leases, complete, reopen, extend, plan md, abandon

## plan-md.test.ts

| Line | Case | Here |
| --- | --- | --- |
| 113 | writes plan.md (index) and one plan/<node-id>.md per build node, with chain metadata | ported (`test_plan_md.py`) |
| 138 | re-running keeps what coders wrote, adds new nodes' files and removes dropped ones | ported (`test_plan_md.py`) |
| 153 | a smoke plan has an empty index; authors are required | ported (`test_plan_md.py`) |
| 165 | refuses an empty Files, Order, Risks or Proof section | ported (`test_plan_md.py`) |
| 176 | refuses a code commit before the commit that filled the plan file | ported (`test_plan_md.py`) |
| 192 | refuses unrecorded departures both ways; recorded ones pass to the gates | ported (`test_plan_md.py`) |
| 218 | other nodes are not held to plan files | ported (`test_plan_md.py`) |
| 232 | --agent needs --run-id; an invalid agent id is not valid chain metadata | ported (`test_plan_md.py`) |
| 242 | a build node without a plan file is refused; a plan filled before the claim and a directory under Files pass | ported (`test_plan_md.py`) |
| 277 | a merge from the base branch is not the node's work; a worktree branch merged back is | ported (`test_plan_md.py`) |
| 298 | a departure is named exactly, not by a longer path that contains it | ported (`test_plan_md.py`) |
| 314 | a Departures item names every path in its list (comma and `and`), never one in its reason | ported (`test_plan_md.py`) |
| 341 | the node's own plan file listed under Files counts as changed when the node changed it | ported (`test_plan_md.py`) |
| 354 | the node's own plan file listed under Files and not changed after the claim is not refused | ported (`test_plan_md.py`) |
| 371 | Files takes list items of paths: a glob or a bare line is refused | ported (`test_plan_md.py`) |
| 382 | reads a plan file with CRLF line endings and a heading with trailing text | ported (`test_plan_md.py`) |
| 400 | a node that edits another node's plan file is flagged | ported (`test_plan_md.py`) |
| 420 | plan md refuses before plan extend and without requirements.md or sdd.md; keeps notes that are not node files | ported (`test_plan_md.py`) |
| 446 | code before the plan in a worktree merged back with --no-ff is refused | ported (`test_plan_md.py`) |
| 464 | a worktree that merged the base branch does not bring the base's files into the node | ported (`test_plan_md.py`) |
| 515 | each node is judged on the commits that name it; other nodes' tagged commits are not its work | ported (`test_plan_md.py`) |
| 535 | an untagged commit still counts for every build node | ported (`test_plan_md.py`) |
| 552 | a trailer naming no build node of the plan counts as untagged; one naming two nodes counts for both | ported (`test_plan_md.py`) |
| 631 | reads the line before Claude Code's Co-Authored-By paragraph | ported (`test_plan_md.py`) |
| 645 | a parallel node's commits merged in after the claim are not this node's | ported (`test_plan_md.py`) |
| 663 | reads the line inside the body too | ported (`test_plan_md.py`) |
| 715 | no build node is offered or claimable while a phase 4 node still runs; it is once phase 4 completes | ported (`test_plan_md.py`) |
| 750 | a plan extended before DEV-118 (a build node on its own QA node only): claim refuses it while another phase 4 node runs, and plan next does not offer it | ported (`test_plan_md.py`) |
| 788 | DEV-118 at claim time: a live claim's renewal by its own run passes; a build node that is not claimable says not ready | ported (`test_plan_md.py`) |
| 848 | frozen D-32: a phase 4 node's commit merged after a build node's claim still counts for it, even with a Harness-Node line on the merge | ported (`test_plan_md.py`) |
| 917 | refuses the claim, writing nothing, until plan md's file is committed; the empty template is enough | ported (`test_plan_md.py`; claim's half: plan claim asks `plan_file_problem`) |
| 937 | a directory at the plan file's path is no plan file; nodes before phase 5 need none | ported (`test_plan_md.py`; claim's half: plan claim asks `plan_file_problem`) |
| 955 | a complete build node keeps its own refusal; a node at its plan file's how-to is pointed at a pull too | ported (`test_plan_md.py`; claim's half: plan claim asks `plan_file_problem`) |
| 971 | refuses to dispatch a build node to copilot-cloud before its plan file is committed, calling no API | not carried: Copilot surfaces are withdrawn (D-01, carried REQ-PLT-002) |

## node-trailer.test.ts

| Line | Case | Here |
| --- | --- | --- |
| 6 | reads each line, keeps distinct ids in order, ignores lines that only look alike | ported (`test_plan_md.py`) |
| 16 | stays linear in the number of distinct ids (critic minor: no quadratic dedupe) | ported (`test_plan_md.py`) |
| 23 | splits git log -z output into each commit's message | ported (`test_plan_md.py`) |

## lease-length.test.ts

| Line | Case | Here |
| --- | --- | --- |
| 27 | claim --lease sets the plan's claim and the harness-state lease; heartbeat --lease renews by it, without it by 15 | ported (`test_plan_claim.py`; the lease on harness-state is M13's, owner 2026-12-15) |
| 71 | the bound is the repository's plan.leaseMinutes | ported (`test_plan_claim.py`) |
| 101 | refuses a lease longer than plan.leaseMinutes, or not whole minutes, with a how-to; nothing is claimed | ported (`test_plan_claim.py`) |

## slots.test.ts

| Line | Case | Here |
| --- | --- | --- |
| 75 | a third developer node waits while two hold the squad's two developer slots; an expired lease frees one | later milestone: M13 (role slots on harness-state, owner 2026-12-15) |
| 107 | two executors racing for the last slot: exactly one wins, and the loser re-read the count | later milestone: M13 (role slots) |
| 128 | a claim whose plan write fails releases its lease | plan half ported (`test_plan_claim.py`: a refused claim writes nothing); releasing the harness-state lease is M13's |
| 146 | plan heartbeat renews the lease on harness-state and the plan's claim; a lost lease refuses | plan half ported (`test_plan_claim.py`); the harness-state lease is M13's |
| 172 | a second run's claim of a node whose plan claim looks stale refuses while the first run's lease is live | later milestone: M13 (the harness-state lease decides) |
| 189 | a blocked node gives its slot back | later milestone: M13 (role slots) |

## plan-reopen.test.ts

| Line | Case | Here |
| --- | --- | --- |
| 169 | plan next, claim, status and gate verify agree; its dependants wait; reopening spends no attempt | ported (`test_readiness.py`, gate verify's stale list through `stale_in`) |
| 234 | a node whose verdict is current stays complete, and a re-freeze that changes no file still reopens every phase 3+ node, as gate verify judges it | ported (`test_readiness.py`, gate verify's half through `stale_in`) |
| 254 | a complete phase 3+ node is done only while each gate passes under the current freeze: a changes-required review recorded before the claim keeps it open | ported (`test_readiness.py`) |
| 279 | a dependant running across the re-freeze does not complete while its parent is open again | ported (`test_readiness.py`) |
| 296 | a reopened node waiting for its reopened parent is refused with the status plan status shows | ported (`test_readiness.py`) |
| 311 | a stale human gate of phase 3+ is offered again; a new approval makes it done again | ported (`test_readiness.py`, gate verify's half through `stale_in`) |
| 351 | keeps its earlier commits; the commits made while it was complete (the re-freeze's among them) are not its own | ported at the library level (`test_plan_md.py`: `build_node_problems`) |
| 391 | a commit outside its Files after the re-claim is still its own | ported at the library level (`test_plan_md.py`: `build_node_problems`) |
| 435 | a node that is not ready: no lease, no footprint, no push | plan half ported (`test_plan_claim.py`) |
| 448 | a ready build node whose role has no free slot: no lease and no plan write; only its footprint is recorded, as the overlap check comes first (a held node takes no slot) | later milestone: M13 (the intent footprint and role slots) |
| 479 | a human gate, or an executor its pin refuses: nothing written | plan half ported (`test_plan_claim.py`) |
| 501 | leaves the tests node complete, not reopened, and its review current | ported (`test_readiness.py`): the status half, and DEV-208's reading of outputs changed after a review through gate verify (PR 5a) |

## diagram-lint.test.ts

| Line | Case | Here |
| --- | --- | --- |
| 111 | passes a clean view with a title block and a legend | ported (`test_diagram_lint.py`) |
| 115 | finds overlapping shapes, but not a container's children wholly inside it | ported (`test_diagram_lint.py`) |
| 147 | finds a label that overflows its shape; wrapping, outside labels and the default font size count | ported (`test_diagram_lint.py`) |
| 194 | finds an edge without both ends, and one routed through another shape | ported (`test_diagram_lint.py`) |
| 219 | finds an orthogonal edge with a diagonal leg; waypoints or exit and entry points fix it | ported (`test_diagram_lint.py`) |
| 236 | counts at most 25 shapes besides the title block, the legend and their children | ported (`test_diagram_lint.py`) |
| 252 | needs a title block with a version or change ID and a date, and a legend, on every page | ported (`test_diagram_lint.py`) |
| 271 | refuses a compressed page and malformed XML, and reads a bare mxGraphModel | ported (`test_diagram_lint.py`) |
| 293 | reads XML in one pass: the work grows linearly with the file (growth test) | ported (`test_diagram_lint.py`) |
| 315 | a large view is reported as too many shapes without the pairwise checks: linear work (growth test) | ported (`test_diagram_lint.py`) |
| 344 | stays linear for a large legend, many title blocks and a label full of angle brackets (growth tests) | ported (`test_diagram_lint.py`) |
| 394 | reports hostile labels as findings, not crashes | ported (`test_diagram_lint.py`) |
| 409 | reports a deeply nested file as a finding, not a crash | ported (`test_diagram_lint.py`) |
| 414 | tests a segment against a box's open interior | ported (`test_diagram_lint.py`) |
| 428 | passes a clean file, and refuses with every finding in a directory | later milestone: `sdlc docs diagram` (command map) is not in D-51's M04 command list |
| 478 | lints the uncommitted and committed .drawio under the node's outputs, then completes once they pass | ported (`test_solution_arch.py`: the lint's half and plan complete's) |
| 531 | a failed review counts its attempt and is archived even while the lint refuses; the lint never loses one | ported (`test_solution_arch.py`: the lint's half and plan complete's) |
| 630 | two attributes with no whitespace between them, as in the owner's diagram (line 22) | ported (`test_diagram_lint.py`) |
| 662 | a duplicate attribute, an unquoted value, a stray < or & in a value, an unknown entity | ported (`test_diagram_lint.py`) |
| 681 | the CLI's lint fails the owner's malformed line | later milestone: `sdlc docs diagram` (command map) is not in D-51's M04 command list |
| 702 | stays linear for one tag with very many attributes and a value full of entities (growth test) | ported (`test_diagram_lint.py`) |

## Other files' cases of the functions PR 3 ports

| Case | What | Here |
| --- | --- | --- |
| gates 191, 246 | a tool attestation's minted squad session, reused; HARNESS_SQUAD_SESSION_ID when set | squad-session halves ported (`test_sessions.py`); gate record's halves ported (PR 4, `test_gate_record.py`) |
| gates 374 | --ref must be a GitHub PR review or an Actions run | rule half ported (`test_verdicts.py`); gate record's refusal ported (PR 4, `test_gate_approvals.py`) |
| gates 469 | the freeze human gate completes from its approval, without a claim | complete's half ported (`test_plan_complete.py`); gate record of the approval ported (PR 4, `test_gate_approvals.py`); the case's freeze step comes with freeze |
| gates 664, 697, 748, 771 | complete refuses outputs changed after the review; glob outputs; the plan's own files; a verdict whose commit is not in the branch | ported (`test_plan_complete.py`) |
| gates 936, 970, 1230, 1281 | tests-red-first is the node agent's own; phase 0–2 reviews never stale; human verdicts need a listed approver and a reference; an approver the change adds is none | rule halves ported (`test_verdicts.py`); gate record's halves of 936 and 1281 ported (PR 4, `test_gate_record.py`, `test_gate_approvals.py`); 970's (`test_refreeze_draft.py`) and 1230's (`test_gate_verify.py`) gate verify halves ported (PR 5a) |
| gates-review 131, 164, 181, 212, 229, 242, 324 | the verdict rules | rule halves ported (`test_verdicts.py`; 181's complete half in `test_plan_complete.py`); gate record's halves of 131 and 242 ported (PR 4, `test_gate_record.py`); the gate verify halves of 164, 181, 212, 229 (`test_gate_verify.py`) and 324 (`test_refreeze_draft.py`) ported (PR 5a) |
| gates-review 503 | the squad session cache is one squad's; a malformed HARNESS_SQUAD_SESSION_ID is refused | squad-session half ported (`test_sessions.py`) |
| gates-edges 69 | ULIDs in Crockford base32, time first | ported (`test_sessions.py`) |
| gate-integrity 394, 438 | plan reopen archives verdicts as superseded, keeps attempts; refuses a node that is not complete, a human gate, a frozen phase 0–2 node; needs a reason | ported (`test_plan_reopen.py`); 438's person-only half ported (PR 8a: `sdlc_cli/tests/test_cli.py`) |
| run-integrity 498 | complete refuses the run whose expired lease another run reclaimed | plan half ported (`test_plan_complete.py`); the harness-state lease is M13's |
| regulated 335 | the requester rule holds for any profile not known to allow it | ported (`test_verdicts.py`) |
| run 764 | release clears a crashed run's claim only for that run; another run claims after | plan half ported (`test_plan_claim.py`); the harness-state lease is M13's |

## plan abandon (carried SH-02 §6, sdlc-harness D-58)

sdlc-harness `21adf8c` has no code or cases for it: `test_plan_abandon.py`'s cases are new, from the carried design
(D-52), and `abandonment {by, reason, at}` on the feature record is ADR-0012's.

Departures in PR 3, for the owner to accept (renamed, stricter or deferred):

- The lease is the plan's claim alone; the lease on harness-state and the squad's role slots come with squads in M13.
  Claim, heartbeat and release are library functions (D-51 lists no command for them). Claim's other checks come with
  their milestones: intents, overlaps and budget M13; Host mode and the delivery node M10; a node's repository M16
  (owner, 2026-12-15).
- Complete carries the verdict rules, coverage, the conformance register (REQ-GOV-009), the drawio lint and the
  outputs check (D-44). Not carried yet: Jira approval references (M13; `approval_ref` takes GitHub's only, and its
  how-to drops the Jira clause), the brownfield and migration locks (M11), the attestation binding (PR 4),
  tests-red-first's red commit (PR 5b, with its attached report: `plan_complete.attestation_holds`), awaiting-merge (PR 7a), recipe nodes (M11).
- Stricter (fails closed): an unreadable freeze record makes a phase 3+ verdict stale; a review whose commit is not in
  the branch fails; an agent's passing review with no `reviewedCommit` refuses (upstream skipped the check); a plan that
  is invalid after a write's change is restored and the write refused.
- plan-dag-review 247: upstream fails the commit with a pre-commit hook; the plan write runs no hooks here (PR 1), so a
  held index lock fails it.
- plan md and the conformance build refuse to write or remove through a symbolic link on any path component under
  the repository (not upstream); plan abandon's write is the plan write's, which refuses one too. A write first checks the change is not abandoned, and an index entry
  that cannot be read refuses it.
- plan md writes its YAML frontmatter with ruamel-yaml, sdlc-core's pin, now a dependency of sdlc-state.
- plan abandon without an origin remote checks this checkout only. Not carried yet: the person-only check (the command,
  PR 8), intents and overlap holds (M13), a multi-repository change's other repositories (M16); a three-level change's
  phase and node branches are listed with the rest (PR 7a). gate verify fails an abandoned change (PR 5a, `test_plan_abandon.py`).
- Messages: `harness X` reads `sdlc X` for D-51's commands; other commands' hints are dropped and the text kept;
  upstream decisions read "carried DEV-nnn".
- The conformance register: `calling_run` reads the hooks' record of the validator's run as upstream does; nothing
  writes that record until the runtime does (M06), so until then only a person's `author` builds a register outside
  the tests. Rows go through `sdlc_core`'s JSON loader (duplicate keys, NaN and unsafe integers refused), a rows file
  must be UTF-8 and an unreadable requirements.md is a problem, not a crash.
- The export check is the read-only half of `harness docs diagram export --check`; "not exported by harness docs
  diagram export" reads "no export recorded in its folder's diagram-exports.json". A source, export or manifest that
  is a symbolic link, a FIFO or a device is a stale reason, never read (not upstream); so is one reached through a
  symbolic link in any folder under the root (git lists a diagram under a folder that became a link as removed: it is
  judged, never skipped). The outputs check has three of upstream's four parts: `gitignoreProblems` comes with
  `sdlc init` (PR 8).
- Reads and writes of state files (the plan write, complete's and reopen's verdict archive, the session cache, the
  register's and the evidence's reads, verdicts, plan files and upstream hashes) refuse a committed symbolic link in
  any folder under the root, and read a regular file of bounded size (`sdlc_state.repo_files`; stricter than
  upstream, which follows links).
- Extend: detect is a library (no `sdlc detect`), `roots` replaces `--root` and `replan` `--replan`. Node descriptions
  drop the commands they named (`harness delivery verify`, `harness upgrade recipe`, `harness characterise diff`).
  Stricter: the finder's modules are held to a given root's form, a delivery path under `.claude/` is sdlc init's, and
  a build marker is read only when it is a regular file of at most 1 MiB. Multi-repository extend is platform mode
  and goes to M13 with it (owner, 2026-12-16).

## PR 3's other upstream files

Files whose extend, register, lint or outputs cases PR 3 ports, each in its test module (that module's docstring names
every case left out and why).

| File | Ported | Not here |
| --- | --- | --- |
| greenfield-roots, greenfield-stacks, root-files, root-files-defs, delivery-extend, delivery-line, delivery-node | every extend case (`test_plan_extend.py`), `--replan` and carried DEV-155 included; root-files 668 `outputPathspecs` (`test_plan_extend.py`) | `harness init --stacks` (PR 8); the build-stamp doctor cases (no built CLI); the gitignore cases (PR 8); delivery-extend 363, delivery-node 173's `isBuild` half and 594 (delivery verify, M10); delivery-node 361, 368 (ported, PR 7a) |
| delivery-defs | 173, 194, 211 (`test_plan_extend.py`) | the other definitions cases: ported with M06's prompt rewrite (owner 2026-12-26, D-73; `plan/port-ledger-m06.md`), not M10 |
| plan-extend-repos | 238 `covers` (`test_plan_extend.py`); 451 `literalDir`, 464 `outputPathspecs` (`test_plan_claim.py`) | the rest: platform mode, M13 (owner, 2026-12-16) |
| equivalence, upgrade, init-plugins | equivalence 217, 244, upgrade 189, 200, init-plugins 469 as `later_nodes` cases (`test_plan_extend.py`) | equivalence 256 on, upgrade 235 on: plan next's lock, characterise and the recipe (M11) |
| detect | 44, 91, 104, 126, and 32's and 85's module halves (`test_detect.py`) | the printed tables (no `sdlc detect` command) |
| conformance | 260, 284, 323 (build), 334 (verify), 569 (rows, freeze), 691, 708, 731, 980, 1019, 1064, 1098 (build, verify), 1170, 1250, 1268, 1291, 1327, 1429, 1485, 1530, 1590, 1602, 1672, 1696, 1714, 1804, 1835, 1869 (`test_conformance.py`) | acceptance: 383, 392, 417, 517, 535, 557, 633, 646, 659, 744, 770, 1641 and the conformance-accepted halves of 323, 569, 1098, 1804 ported (PR 5a, `test_conformance_accepted.py`; 464 not carried, ADR-0004; 569's merge half PR 8); the evidence pack, 809–949 (ported, PR 5b); 334's chain check ported (`test_conformance.py`, PR 5a); 1410, 1421 ported through trace build (PR 5c, `test_conformance.py`; their `outcomeAcross` halves in `test_trace.py`); 1619 (ported, PR 7a: `test_branches.py`); 1672's `--help` |
| conformance-cases | 17, 28 (`test_conformance.py`) | — |
| trace, trace-rereview, evidence-review, evidence, evidence-replaces | the read halves: trace 87, trace-rereview 66, 75, 232, 244, 331, evidence-review 250, evidence 265, evidence-replaces 247, 350 (`test_trace.py`, `test_evidence.py`) | evidence build and evidence attach: PR 5b (below); trace build: PR 5c (below) |
| solution-arch | 490, 513's plan complete and gate verify halves (`test_solution_arch.py`); 313, 323, 346's freeze halves (`test_freeze.py`, PR 4); 192, 346's gate verify half, 377, 395, 820 (`test_gate_verify_solution_arch.py`, PR 5a) | the render's record and check, 609, 639, 730, 793, 832: PR 5b (below); the render's run waits with the draw.io export; 233 (the footprint, M13) |
| run-integrity | 110, 137, 156, 184, 215, 243, 272, 323, 329, 336, 377, 535, 564, 586, 636, 656 (`test_node_outputs.py`); 498, 680's plan halves (`test_plan_complete.py`) | — (gate record's authors, 401–473, 608, 617: ported in PR 4, `test_gate_sessions.py`) |
| diagram | the `--check` halves: 198, 291, 442, 535, 558, 589, 639, 1237, 1297 (`test_diagram_export.py`) | the export itself with 708 `contentBounds` (its frame), `--adopt` and settings options: later milestone: `sdlc docs diagram` (command map) is not in D-51's M04 command list |



# PR 4: gate record

`gate_record` (library function; the `sdlc gate record` command and `--file` are PR 8's), with `review_sessions`,
`diff_hash`, `verdict_shape`, `approvals`, `gate_binding` and `github` (the one GitHub Protocol, D-50). Tests:
`test_gate_record.py`, `test_gate_sessions.py`, `test_verdict_shape.py`, `test_gate_approvals.py`, and the gate record
halves in `test_governance_anchors.py`. The hook's records are written by the tests (`gate_hooks.py`): nothing in this
repository writes them until the runtime's hooks (M06).

## gates.test.ts

| Line | Case | Status |
|------|------|--------|
| 160 | refuses a summary over the schema's limit with its length and the limit, and points the detail to findings | ported: `test_gate_record.py` |
| 191 | records a tool attestation with change, node, gate, time and a minted squad session it reuses | ported: `test_gate_record.py` |
| 223 | a passing clarified needs clarifications.md to pass its re-check when it is recorded | `test_gate_record.py` |
| 246 | uses HARNESS_SQUAD_SESSION_ID when it is set | ported: `test_gate_record.py` |
| 261 | refuses a gate the node does not have, and a recorder whose agent does not produce the gate | ported: `test_gate_record.py` |
| 282 | a verdict without reviewer.id is told to name it | ported: `test_gate_record.py` |
| 293 | a review needs the reviewer's agent run and the authors | ported: `test_gate_record.py` |
| 311 | human verdicts need --ref and a listed approver; regulated: not the requester | ported: `test_gate_approvals.py` |
| 374 | --ref must be a GitHub PR review or an Actions run | ported: `test_gate_approvals.py` |
| 405 | rejects unreadable or schema-invalid input | ported: `test_gate_record.py` |
| 434–600, 664–835 | freeze, plan complete and plan extend cases | their own ports; here nodes are added to the plan by hand |
| 602 | a review passes with a fresh reviewer; one whose reviewer is an author, or from another change, is refused | gate record and gate verify halves ported: `test_gate_record.py` (PR 5a) |
| 620 | re-checks clarified: every question in clarifications.md answered or waived | ported (`test_gate_verify.py`, PR 5a) |
| 835, 899 | a passing tests-red-first is re-checked at record time | ported (`test_gate_record.py`, PR 5b: record, verify and complete read the attached report) |
| 936 | tests-red-first is the node agent's own attestation | ported: `test_gate_record.py` |
| 982 | --human --pr reads the approval from the pull request itself | ported: `test_gate_approvals.py` (its approval is an APPROVED review: ADR-0004) |
| 1090 | --human --pr refuses another branch's PR, a full first page, a dismissed or someone else's approval | ported: `test_gate_approvals.py` (APPROVED reviews; the lite how-to and the uncounted-comment note are not carried: ADR-0004) |
| 1230 | checks human verdicts: a listed approver; a verdict without a reference is invalid | ported (`test_gate_verify.py`, PR 5a) |
| 1281 | an approver the change adds to its own plan and squad file is not an approver | ported: `test_gate_approvals.py` |
| 1372 | gate record refuses a review of a commit at which the gate was not yet waiting; one of a later commit counts | ported: `test_gate_approvals.py` |
| 1393 | a reviewed commit whose plan is not JSON, or a node missing there, does not count | ported: `test_gate_approvals.py` |
| 1415, 1452 | gate verify, plan complete and freeze refuse an approval that predates its gate or another node cites | 1415's plan complete and gate verify halves (`test_gate_approvals.py`, PR 5a); 1452 is freeze's (`test_freeze.py`) |
| 1475 | one approval, one gate: the same review, run or Jira transition written another way | gate record and gate verify halves ported: `test_gate_approvals.py` (PR 5a); the keys in gate-binding.test.ts |
| 1515 | gate record refuses while a verdict of the change cannot be read | ported: `test_gate_approvals.py` |
| 1526, 1550, 1575 | gate verify reports an unreadable history verdict once; refuses an approval not in this branch, or whose commit is abbreviated or missing | ported (`test_gate_approvals.py`, PR 5a; 1526's gate record line in 1515's case) |

## gates-run.test.ts

| Line | Case | Status |
|------|------|--------|
| 85, 93, 101, 168, 191, 199, 208, 248, 259, 268, 277, 336, 349, 358 | the calling run: fresh, bound to its agent, used once; the owner rule for attestations; hostile ids quoted | ported: `test_gate_sessions.py` |
| 116, 135 | a `worktree-agent-*` branch's change from HARNESS_CHANGE_ID; the shipped hook's own record | M06 (the runtime's hooks) |
| 216 | finds the change and the record from a node worktree | the record read from the main checkout ported (`test_gate_sessions.py`); the change from a node worktree (M07, the worker's worktrees) |

## run-integrity.test.ts

| Line | Case | Status |
|------|------|--------|
| 401, 416, 430, 453, 466, 473, 608, 617 | a review's authors and squad session from the hooks' records | ported: `test_gate_sessions.py` |

## review-authors.test.ts

| Line | Case | Status |
|------|------|--------|
| 188, 202, 238, 263, 277, 300, 325, 336, 356, 367, 385, 396, 420 | authors are the runs whose recorded commits changed the node's outputs in the reviewed range | ported: `test_gate_sessions.py` (commits on a branch of the checkout, their HEAD moves recorded as the hook does; upstream ran the shipped hook in Claude Code worktrees) |

## gates-review.test.ts

| Line | Case | Status |
|------|------|--------|
| 131 | refuses a critic-verdict, or any gate on another agent's node, recorded as kind tool | gate record half ported: `test_gate_record.py` |
| 205 | --ref must be an https URL | ported: `test_gate_approvals.py` |
| 242 | only the second of two authors colliding with the reviewer is still caught | gate record half ported: `test_gate_record.py` |

## gate-integrity.test.ts, gates-edges.test.ts, gates-diffhash.test.ts, re-review-3.test.ts

| Case | What | Status |
|------|------|--------|
| gate-integrity 211 | a tool verdict records HEAD; tests-red-first needs its red commit; an unknown key is refused by name | ported (`test_gate_record.py`; the "no red commit" re-check in PR 5b); the hint naming `harness evidence attach` is dropped (D-51) |
| gate-integrity 249 | every problem at once | ported: `test_gate_record.py` |
| gate-integrity 506 | no JSON object; a reviewer kind other than agent or tool; a --file that is a directory or over 1 MiB | the first two ported (`test_gate_record.py`); `--file` ported (PR 8a: `sdlc_cli/tests/test_cli.py`) |
| gate-integrity 275 | `--file` | ported (PR 8a: `sdlc_cli/tests/test_cli.py`) |
| gates-edges 75, 105 | a person's verdict must use --human; an unknown node is invalid usage | ported: `test_gate_record.py` |
| gates-edges 268 | clarified re-check (first half) | ported (`test_gate_verify.py`, PR 5a); the record-time check is gates 223's |
| gates-diffhash 103, 111, 225 | a review's sha256 is the harness's; an attestation carries none; a review it cannot hash is refused | ported: `test_gate_record.py`; 103's gate verify half in `test_gate_verify_diffhash.py` (PR 5a) |
| re-review-3 107 | a reviewedCommit that is not HEAD or behind it is refused (citations) | ported: `test_gate_record.py` |

## gates-rereview.test.ts, plan-dag.test.ts

| Case | What | Status |
|------|------|--------|
| gates-rereview 150 | --human needs reviewedCommit, in this branch | ported: `test_gate_approvals.py` |
| gates-rereview 201 | the requester is a GitHub login: "cannot approve" | ported: `test_gate_approvals.py` (plan create's half: `test_plan_create.py`) |
| plan-dag 517 | an approval by PR without --human | ported: `test_gate_approvals.py` |

## regulated.test.ts, m13-edges.test.ts (approvals read from GitHub)

| Case | What | Status |
|------|------|--------|
| regulated 207 | refuses the requester's own approval, even though GitHub shows their approving review | ported: `test_gate_approvals.py` |
| regulated 215 | accepts a named approver whose approving review GitHub shows, then freezes | gate record half ported: `test_gate_approvals.py`; freeze half `test_freeze.py`; gate verify half (PR 5a) |
| regulated 232 | the approver's identity from GitHub: forged, unapproved, stale or foreign reviews refused | ported: `test_gate_approvals.py` |
| regulated 271, 285 | gate verify and freeze re-read every recorded approval from GitHub | the record step ported and the re-read asserted on `approval_problems` (`test_gate_approvals.py`); freeze's 285 in `test_freeze.py`; 271's gate verify re-read through `spec_failures` (PR 5a) |
| regulated 296 | an environment approval on an Actions run is read from GitHub as well | gate record and gate verify halves ported: `test_gate_approvals.py` (PR 5a) |
| regulated 1043 | a review of the same commit on another PR or a fork's is refused; a run of another branch too | ported: `test_gate_approvals.py` |
| regulated 1152 | a later CHANGES_REQUESTED withdraws an approval; a later APPROVED of the same commit keeps it | ported: `test_gate_approvals.py` |
| regulated 1179 | sequential gates, one approver: a descendant's approval keeps the earlier, another commit's withdraws | gate record half ported; its gate verify checks asserted on `approval_problems`, the function gate verify calls (`test_gate_approvals.py`), and gate verify itself through `spec_failures` (PR 5a) |
| regulated 1278 | the PR's author never approves it; GitHub's odd answers are problems, not crashes | ported: `test_gate_approvals.py` |
| regulated 1312 | an environment approval counts only on a run of the harness's own workflow in this repository | ported: `test_gate_approvals.py` |
| regulated 1713 | the latest decisive review is taken by review id, whatever order GitHub lists them in | ported: `test_gate_approvals.py` |
| m13-edges 52 | an origin that is not GitHub, an Actions run GitHub cannot show or that ran another commit | ported: `test_gate_approvals.py` |

regulated 335 is `test_verdicts.py`'s (PR 3). The rest of regulated.test.ts and m13-edges.test.ts (evidence, audit,
branch protection, models policy, budgets, security thresholds) is not gate record's.

## gate-binding.test.ts, approved-wording.test.ts, verdict-example.test.ts

| Case | What | Status |
|------|------|--------|
| gate-binding 6, 19, 39, 48 | `approval_key` | ported: `test_gate_approvals.py` |
| approved-wording 14, 46, 53, 56, 64 | `starts_approved`, `lite_approval_how_to`, `uncounted_approval_note` | not carried: ADR-0004, P-05 and REQ-GOV-005 withdraw owner decision 23 (the PR author's "Approved" comment); `test_gate_approvals.py` refuses it on lite |
| approved-wording 97, 137 | the CLI's messages and the definitions say the first line is just "Approved" | not carried: the rule is withdrawn (ADR-0004). The comment path that `orchestrator.md` (lines 89, 348) and the spec-freeze skill (lines 56, 80) still name goes with the prompts' rewrite (M06) |
| verdict-example 53, 64, 76, 95, 99, 116 | the verdict's shape and the skills' examples | ported: `test_verdict_shape.py`, but the command prose in the skills (53's last two lines, 99's pipe lines): M06 |

## governance.test.ts

The gate record halves of 161, 179, 190, 204, 217, 233, 273, 281, 325, 378, 388 and 410 are ported in
`test_governance_anchors.py` (the rows above are flipped).

## Not ported in PR 4, each with where it goes

- A Jira approval (`jiraApproval`, gate-jira.test.ts): refused with a message naming M13.
- Gates given on phase PRs and writer heads (`gateCuts`, `gatePr`, `writerHead`, `approvalChange`, `waitingOnPhase`):
  ported in PR 7c (its section).
- A passing attestation's re-check: tests-red-first (ported in PR 5b, with its attached report); characterisation-green and equivalence (M11);
  delivery-valid (M10, any pass). Each refused naming where it comes.
- The clarified re-check at record time is `clarifications.clarified_problems`.
- `attestationProblems`: not ported here (caller wires it).
- `plan complete` and `freeze` apply the binding (`plan_complete.binding_holds`, `freeze`); `freeze` reads a regulated
  approval from GitHub (`approval_problems`). `gate verify`'s use of both: PR 5a (`gate_verify._verdicts`).

## Departures

- Messages: "harness gate record" is "gate record"; "the verdict on stdin" is "the verdict"; the unknown-key message
  does not name `harness evidence attach` (not ported).
- A run's Actions approvals are one read (`GitHub.workflow_run` carries `approved_by`), so a run GitHub cannot show is
  one message ("cannot read the run … on GitHub"), not upstream's separate approvals read.
- `--pr` reads every page of reviews through the GitHub interface, but 100 reviews or more still refuse, as upstream's
  one page did.
- The binding's reference index treats a verdict folder reached through a link as unreadable (never read through),
  and every read goes through `repo_files` (CLAUDE.md rules 19, 21; upstream follows links).
- DEV-202's runs of change `none` in a linked worktree (`unboundRuns`) are not carried (an upstream legacy).
- review-authors is simulated without Claude Code worktrees: a run's commits are made on a branch of the checkout and
  its HEAD moves recorded in the hook's shape; the hook's records are removed after each call, as upstream's hookSim.
- `github` is a required keyword of `gate_record`; the tests pass `FakeGitHub`.
- Stricter than upstream's `attest.ts` (security review): the regulated re-check of a review refuses a PR whose base is
  not the change's base (upstream checked only its head; `--pr` already checked both), and of an environment approval
  refuses the run's triggering actor (`WorkflowRun.actor`), as a PR's author never approves it. No closed-PR or
  run-conclusion check is added.
- Owner decision 23 (on lite, the PR author's "Approved" Comment review approves) is not carried: ADR-0004, P-05 and
  REQ-GOV-005's carry-over row withdraw it, so `--pr` counts only APPROVED reviews in every profile.
- A bare Jira browse URL (no focused transition or comment) is not a Jira approval: it gets `--ref`'s usage error;
  only the focused form gets the M13 refusal.



# PR 4: freeze, re-freeze, clarifications

Library functions (D-51 gives `freeze` no `sdlc` command): `freeze` (`sdlc_state.freeze`), the binding rule
(`gate_binding`), the re-freeze from a draft (`refreeze_draft`, carried D-45), the clarifications reader and
`clarified_problems`, the re-check gate record calls (`clarifications`), and `readiness`, which reads a node a re-freeze
reopened as pending in plan next, claim, status and complete (carried DEV-180). Verdicts in the tests are fixture
files: gate record is ported beside this part. Each test module's docstring lists the halves it leaves out.

## gates.test.ts

| Line | Case | Here |
| --- | --- | --- |
| 223 | a passing clarified needs clarifications.md to pass its re-check when it is recorded | the re-check ported (`test_clarifications.py`); gate record's refusal in `test_gate_record.py` |
| 434 | refuses without a passing human approval on the freeze node | ported (`test_freeze.py`) |
| 442 | hashes the spec files like sha256sum, records the approval and sets plan.specFreeze | ported (`test_freeze.py`) |
| 510 | re-freezing needs --supersede, a re-review and a new approval; the old record is kept | freeze and gate verify halves ported (`test_refreeze_draft.py`, PR 5a) |
| 535 | a first freeze refuses design/ (carried DEV-167) | ported (`test_freeze.py`) |
| 569 | phase 3's design outputs never block a re-freeze and are never frozen (carried DEV-167) | freeze and spec-integrity halves ported (`test_refreeze_draft.py`, PR 5a) |
| 620 | re-checks clarified: every question answered or waived | ported (`test_clarifications.py`) |
| 1338 | the freeze record names the requester recorded at plan create | ported (`test_freeze.py`) |
| 1393 | a reviewed commit whose plan is not JSON, or a node missing there, does not count | the binding rule's half ported (`test_freeze.py`); gate record's in `test_gate_approvals.py` |
| 1452 | freeze refuses an approval of a commit at which the freeze gate was not yet waiting | ported (`test_freeze.py`) |
| 1475 | one approval, one gate: the same review or run written another way is the same | GitHub half ported (`test_freeze.py`); Jira transitions M13 |

## gates-review.test.ts

| Line | Case | Here |
| --- | --- | --- |
| 254 | refuses before phases 0–2 are complete | ported (`test_freeze.py`) |
| 260 | refuses an approval given before a later spec edit | ported (`test_freeze.py`) |
| 269 | refuses when the spec changed after its critic review | ported (`test_freeze.py`) |
| 280 | re-validates the approval it freezes on | ported (`test_freeze.py`) |
| 297 | a re-freeze needs a re-review and an approval of the new text, not a later clock | freeze and gate verify halves ported (`test_refreeze_draft.py`, PR 5a) |
| 400, 422, 443 | clarified: Qn sections, heading formats, subheadings and fenced code | ported (`test_clarifications.py`) |
| 477 | freeze refuses unknown files in the spec folder and writes a schema-valid record | ported (`test_freeze.py`) |

## gates-rereview.test.ts (PR 4's rows)

| Line | Case | Here |
| --- | --- | --- |
| 106 | refuses clarified recorded as a review; verify re-checks a hand-written one | the re-check ported (`test_clarifications.py`); gate verify's half (`test_gate_verify.py`, PR 5a); gate record's refusal is the verdict rules' (`test_verdicts.py`) |
| 166 | an approval of an earlier commit does not cover a spec edit made after it | ported (`test_freeze.py`) |
| 184 | an unapproved spec edit pushed by another clone is not frozen | ported (`test_freeze.py`) |
| 224 | commits to plan.md after the approval do not make it stale | ported (`test_freeze.py`) |
| 235 | plan complete refuses a phase 3+ verdict recorded against an earlier freeze | ported (`test_refreeze_draft.py`) |
| 280 | freeze refuses a freeze record that is gone; verify flags a record of another change | freeze and verify halves ported (`test_freeze.py`, the other change's record read by the re-freeze too; PR 5a) |

## gates-edges.test.ts, gate-verify-pending.test.ts

| Case | What | Here |
| --- | --- | --- |
| gates-edges 112 | refuses an uncommitted spec, a missing sdd.md and a plan without a freeze node | ported (`test_freeze.py`) |
| gates-edges 268 | clarifications without questions, and a regulated requester's own approval | clarifications half ported (`test_clarifications.py`); the approval's gate verify half (`test_gate_verify.py`, PR 5a) |
| gate-verify-pending 158, 219 | the open questions, named and counted | the reader's halves ported (`test_clarifications.py`); the note (`pending_gate_notes`, `test_gate_verify_pending.py`, PR 5a; the `sdlc gate verify` line that prints it, PR 8a: `sdlc_cli/tests/test_cli.py`) |
| gate-verify-pending 238 | the reader: fences closed or not, linear in the file's size (growth test) | ported (`test_clarifications.py`) |

## solution-arch.test.ts, chain.test.ts, regulated.test.ts (the freeze's cases)

| Case | What | Here |
| --- | --- | --- |
| solution-arch 313, 323 | refuses an architecture uncommitted, or changed after the approval or the reviews | ported (`test_freeze.py`) |
| solution-arch 346 | freezes the spec files only; an architecture change needs a re-freeze | freeze half ported (`test_freeze.py`); verify's (`test_gate_verify_solution_arch.py`, PR 5a) |
| chain 454, 520, 617 | a malformed dependsOn; frontmatter that is not YAML | the halves read in this repository ported (`test_freeze.py`); the provider halves M16 |
| chain 418 | resolves each dependsOn on the provider's branch and records its hash in inputs | M16 (multi-repository changes); until then a dependsOn naming another repository's file is refused (`test_freeze.py`) |
| chain 434, 473, 501, 538, 639, 656, 671 | the provider repository's reads | M16 |
| chain 560 | never freezes plan.md, plan/ or conformance.md | freeze and chain halves ported (`test_freeze.py`, `test_chain.py`) |
| regulated 215, 285 | a regulated freeze reads the approval from GitHub (`approval_problems`) | the freeze halves (`test_freeze.py`); 215's gate verify half (`test_gate_approvals.py`, PR 5a); 232, 271, 296, 1043, 1179, 1312 are gate record's (`test_gate_approvals.py`) |

## refreeze-draft.test.ts

| Line | Case | Here |
| --- | --- | --- |
| 154 | copies the draft byte for byte, removes it, archives the old record and commits it all once | freeze and gate verify halves ported (`test_refreeze_draft.py`, PR 5a) |
| 190 | a complete spec node and freeze node block neither the second review, the approval nor the re-freeze | ported |
| 207 | stamps a draft with the upstream it will have once applied | ported (`test_refreeze_draft.py`): the freeze half, the stamp half (`chain_stamp`, a library function in PR 5a; the orchestrator's typed tool in M06) and gate verify's chain check |
| 244 | chain stamp refuses a draft file that is not requirements.md or sdd.md | ported (`test_refreeze_draft.py`, PR 5a) |
| 269 | refuses a draft whose requirements.md would leave the frozen sdd.md's upstream stale | ported (the `harness chain stamp` hint dropped) |
| 294, 302, 310, 325 | a draft changed after the approval or uncommitted; an approval or a review of another commit, or none | ported |
| 341, 356, 365 | a path outside the spec set, intent.md, a second draft folder; a link in the draft; an edit beside the draft | ported |
| 378 | an empty draft folder is no draft; an edit in place is never re-frozen | freeze and gate verify halves ported (PR 5a) |
| 403 | an executable file, a draft path that is a file, a dependsOn change, invalid frontmatter | ported (four tests) |
| 435, 449, 472 | a frozen folder that is a link; a hand-edited critic review; a second re-freeze | ported |
| 500, 511, 518, 533, 542 | review round 1's refusals; a person's own draft re-freezes | ported |
| 553, 687, 696 | chain stamp's refusals and its reading of a draft | ported (`test_refreeze_draft.py`, PR 5a) |
| 583 | a commit that fails after the copy puts the spec, the draft and the record back | ported (a held index lock fails the commit: the plan write runs no hooks) |
| 603 | refuses until the solution architecture is stamped against the draft and reviewed again | freeze and gate verify halves ported (a fixture stamps the document; PR 5a) |
| 666 | a draft of more than 1000 files, or a file over 16 MB | ported |
| 726 | a frozen file removed in place is refused with the how-to | freeze and gate verify halves ported (PR 5a) |
| 740 | an intent.md or a dependsOn change in a draft is a new change | ported |

Departures in PR 4, for the owner to accept (renamed, stricter or deferred):

- Messages drop upstream's `run harness freeze …`, `harness gate record …` and `harness chain stamp …` hints (D-51
  gives those no `sdlc` command) and keep the rest; "use --supersede" stays, as the option is named upstream. A stale
  solution architecture reads "stamp it with the draft in place, commit it, have the solution-arch node reviewed
  again".
- Stricter (a security review): the spec node's and the solution-arch node's critic reviews pass the verdict rules on
  every freeze, as the approval does ("<node>'s critic review does not count: …"); upstream judged them on a re-freeze
  from a draft only.
- Stricter (CLAUDE.md rules 19, 21): the spec walk refuses a symbolic link or anything not a regular file or folder
  (upstream followed links); the record, its archive and every draft copy are never written through a link; the
  freeze record, the spec files, the clarifications and the solution architecture are read bounded and as data; a
  freeze record naming a file outside the spec set is "not a valid freeze record"; a part of a copy's path that cannot
  be examined (`lstat`) for any reason but its absence fails with that error rather than passing (upstream's catch-all
  let it pass).
- Stricter: every check of a re-freeze, the hashes included, runs before the first write (upstream re-walked the spec
  after the copy); a re-freeze whose freeze record cannot be read says "<record> is not a valid freeze record" with a
  draft too (upstream: "the current freeze record cannot be read").
- The binding rule (carried DEV-099) is `gate_binding.binding_problems`, shared by gate record, freeze and plan
  complete. Jira transitions as approvals are M13's.
- Not carried yet: a `dependsOn` on another repository's file (M16) is refused; the views of a merged change (carried D-56)
  with PR 8 (merge_request). DEV-208 (a node whose outputs changed after its review reads as open again) and `chain_stamp` (a
  library function; the orchestrator's typed tool in M06) came with gate verify in PR 5a.
- A failing pre-commit hook stands in upstream's tests for a failed commit; the plan write runs no hooks, so a held
  index lock fails it here (as in PR 3).

## PR 5a: gate verify (gate-verify-pending.test.ts, conformance acceptance)

| Case | What | Here |
| --- | --- | --- |
| gate-verify-pending 69, 87, 107, 119, 141 | the note on a gate that a node still needs a verdict for: who records it, five named, awaiting-merge not named, none once recorded | ported (`test_gate_verify_pending.py`); the `gate verify: ok (…)` line and `--json` `notes` ported (PR 8a: `sdlc_cli/tests/test_cli.py`) |
| gate-verify-pending 126 | a two-level node worktree reads its own checkout's verdicts | M07 (node worktrees, the worker's) |
| gate-verify-pending 158, 219 | clarified's note counts and names the open questions | ported (`test_gate_verify_pending.py`) |

## PR 5a: gate verify's other cases

| Case | What | Here |
| --- | --- | --- |
| gates 478, 498 | an edit to a frozen file fails spec-integrity for that change only; a merged change's freeze binds nothing | ported (`test_gate_verify.py`) |
| gates 1258 | a complete node needs its passing verdicts; verify reports ok when everything holds | ported (`test_gate_verify.py`; the ok line ported, PR 8a: `sdlc_cli/tests/test_cli.py`) |
| gates 1308 | a committed human verdict whose approver exists only on the change branch | ported (`test_gate_verify.py`) |
| gates 835, 899 | a tests-red-first attestation without its red commit | the red-commit halves ported (`test_gate_verify.py`); the attached report's, PR 5b (`test_gate_record.py`, `test_gate_verify.py`) |
| gates-review 379 | a cleared specFreeze, a missing or malformed record, without crashing | ported (`test_gate_verify.py`) |
| gates-edges 149, 216, 290 | unreadable verdicts, unknown node gates, other changes; a red-first without a red commit, a review without session; a frozen file that disappears | ported (`test_gate_verify.py`) |
| gates-edges 171 | security and validator attestations need their attached reports | ported (`test_gate_verify.py`; security's scan reports in PR 5b) |
| gate-integrity 186 | names the node and gate, with and without a gate, while the node is still running | the failures ported (`test_gate_verify.py`); the ✗ line ported (PR 8a: `sdlc_cli/tests/test_cli.py`) |
| gate-integrity 473 | a gate name that is no gate and no check of its own is refused, listing them | the function half ported (`gate_verify` and `pending_gate_notes` raise UsageError, `test_gate_verify.py`); exit code 2, upstream's `--gate` wording and `--skip-gate`'s own refusals ported (PR 8a: `sdlc_cli/tests/test_cli.py`) |
| gate-integrity 571, 620 | a complete node's stale or malformed diagram exports, under its gate, with the way back | ported (`test_gate_verify.py`) |
| gate-integrity 338, 488, 708 | a review stale once its outputs change (carried DEV-208); an unreadable reviewed commit is stale; a manifest-only change keeps the node complete | ported (`test_readiness.py`, through `stale_in`) |
| regulated 563 | fails until the base branch records enforcement github | ported (`test_gate_verify.py`) |
| gates-diffhash 138, 144, 153, 160, 168, 190 | a merge-in that changes a node's inputs or outputs makes its review stale; an unrelated one, or the change's own commit, does not; a hand-edited hash; an unreadable base fails closed | ported (`test_gate_verify_diffhash.py`) |
| gates-diffhash 200 | under a release the diff hash is not judged | M13 (releases) |
| chain 60, 96, 108, 126, 136, 155, 175, 187, 770 | chain stamp: what it writes, what it refuses, the frontmatter it reads | ported (`test_chain.py`; `chain_stamp` is a library function, the orchestrator's typed tool in M06) |
| chain 210, 238, 268, 298, 321, 696, 720, 755 | the chain check: a changed or missing upstream, invalid frontmatter, links, the artifacts it reads | ported (`test_chain.py`; 210 and 238 through gate verify in `test_gate_verify.py`) |

Departures in PR 5a, for the owner to accept (renamed, stricter or deferred):

- gate verify is the library function `gate_verify` (D-51); it returns the failures, and `pending_gate_notes` the note.
  The `sdlc gate verify` command that prints them is PR 8's.
- The pending note drops upstream's "with harness gate record --node <n> --gate <g>" (an agent operation, a typed tool
  from M06); a person's approval reads "a person's approval on the change PR".
- conformance-accepted finds the change PR as the open pull request whose head is the change's branch, or the one `pr`
  names; none, or several, fail closed (upstream's `gh pr view <branch>` took GitHub's choice). The PR's `head_repo`
  is not compared (owner question). Its lite message drops the PR author's Comment approval (ADR-0004);
  `acceptedBy` is the evidence pack's (`conformance_acceptance`, PR 5b); `underRelease` comes with releases (M13). `register_hash` writes the
  canonical JSON with non-ASCII escaped, so a register with non-ASCII text hashes differently from upstream's; the hash
  is only compared with itself.
- The render check (`docs render`'s PDF and DOCX in the evidence index) came with PR 5b (`render_problems`).
- Beyond upstream (fail closed): a verdicts or history folder gate verify cannot read (a file, a link, or reached
  through one) is reported, never listed as empty or through the link; the post-freeze check fails when the base is not
  here, the freeze record is not in HEAD or git cannot recompute a merge; a merge is recomputed with attributes from the
  empty tree, so no merge driver the change's .gitattributes names runs (git 2.40 or later); a linked
  clarifications.md is not read for the note.
- gate verify fails an abandoned change with only that line (carried SH-02 §6).
- `docs-valid`'s re-check is upstream's `docs validate`, which no milestone of the build plan or the command map places
  yet; until the owner places it, a recorded docs-valid attestation fails "its re-check, docs validate, is not placed in
  the build plan yet (D-52)" (owner question).
- Upstream's `droppedIntent` (a plan without an intent, with intent-accepted selected) is not ported: no intent record
  can exist until intent consume (M13), so it comes with intent there.
- The enforcement failure reads "protect the integration branch, then run sdlc init (D-49)": D-49 picks `github` from
  branch protection alone (upstream: "set up branch protection and environment reviewers, then run harness github
  detect").
- Beyond upstream (CLAUDE.md rule 19): a validator attestation's traceability.json must be a file, not a link; a chain
  upstream reached through a folder link inside the repository is reported, never hashed through it.
- As upstream, a git error reading the state branch (the abandoned check's `change_record`) or the change's history
  (post-freeze, the render stand-in, `touches_diagrams`) raises rather than returning a failure; the `sdlc gate verify`
  command (PR 8) reports any exception as a failure. As upstream too, a gate selection skips a verdict file of another
  gate before its name is checked, so a mislabelled file is reported by a full verify only.
- `safe_git` and `safe_git_bytes` hold upstream's 8 MiB bound by default for every caller; `safe_git` still reads text
  with `\r\n` and `\r` as `\n`, as before the bound.
- `baseCommit` and `safeGitPaths` (governance-units 37) are re-placed to the first command that compares with a PR's
  base (`models`, `mcp`, `login`, the squad check's `--base`): upstream's gate verify has no `--base`.

## PR 5b: the evidence pack and docs render's record and check

| Case | What | Here |
| --- | --- | --- |
| evidence 96, 108, 118, 175, 184, 194, 286 (build), 355 | evidence build: the pack, model access, the PR number, verdicts, approvals, versions, a docs-only plan | ported (`test_evidence_build.py`) |
| evidence 265, 286, 323, 335 (attach halves) | evidence attach: the index, its links, re-attaching, a node's test report | ported (`test_evidence_attach.py`) |
| evidence 153 | the MCP servers a change used, from its audit log | M06 (the policy plugin's tool-call records, owner 2026-12-17); until then the pack lists none with a warning |
| evidence-version 95 | `versions.harness` | ported (`test_evidence_build.py`; the installed sdlc-state's version) |
| evidence-replaces 93, 140, 247, 305, 322, 350, 392, 408, 428 (attach), 475, 494, 513, 530, 544 | replacing an attachment, its history copy, the index's rules | ported (`test_evidence_attach.py`) |
| evidence-replaces 262, 374, 428 (gate) | tests-red-first and security read the newest report | ported (`test_gate_verify_evidence.py`) |
| evidence-replaces 279 | the pack lists the newer copy and notes the replaced one | ported (`test_evidence_build.py`) |
| evidence-replaces 588; stacks 567 | a repeated `--kind`; attaching several files at once | the command's (PR 8) |
| stacks 619 | gate verify reads a failing TRX report as red | ported (`test_gate_verify.py`) |
| evidence-review 111, 151, 278, 300 | attach's halves of the critic's evidence findings | ported (`test_evidence_attach.py`) |
| evidence-review 170, 331 | scan counting follows SARIF; only suppressions all accepted suppress | ported (`test_evidence_build.py`) |
| evidence-review 233, 242, 250 (build), 269 | the build's halves: a claimed node, the regulated refusal, current traceability, the PR number | ported (`test_evidence_build.py`; 242 names M13, D-52) |
| evidence-sarif 17, 63, 81 | `sarifScans`, `securityBlockOn` | ported (`test_evidence_sarif.py`) |
| tdd 7–170 (all 11) | a test's criteria from its name; a report's results per criterion | ported (`test_tdd.py`) |
| stacks 654, 722, 760, 845, 905, 955, 996, 1027, 1065, 1095 | `tddCommits` through evidence build | ported (`test_tdd_commits.py`) |
| regulated 505, 549, 879 (tddCommits half) | evidence-complete, section by section; the gate in regulated only; tddCommits recomputed | ported (`test_evidence_complete.py`); the auditRefs proofs are M13's (they read the shipped log) |
| regulated 472, 492, 1351, 1384, 1455, 1486, 1497, 1554, 1563, 1584, 1603 (store half), 1634, 1692 | the regulated build with the audit log; auditRefs against the local log and the store | M13 (the shipped log and the audit store); 1603's skip half is `test_gate_verify.py`'s |
| regulated 581, 1104 | security at the regulated floor; broken scan reports | ported (`test_gate_verify_evidence.py`) |
| gates 835, 899; gates-edges 171; gate-integrity 211 | tests-red-first and security read their attached evidence | ported (`test_gate_record.py`, `test_gate_verify.py`) |
| conformance 809, 843, 869, 888, 901, 918, 949 | the pack's conformance section and who accepted it | ported (`test_evidence_build.py`) |
| post-merge 437 | evidence build on a post-merge branch | its refusal ported (`test_evidence_build.py`); the post-merge plan is PR 8's (merge_request) |
| solution-arch 609, 639 (record and check), 730 (embeds), 793 (record), 832 | the render hash, the recorded pair, gate verify's render check, attach refusing the render's kind | ported (`test_solution_render.py`, `test_gate_verify_solution_arch.py`, `test_evidence_attach.py`) |
| solution-arch 639 (run), 698, 730 (pandoc's arguments), 793 (temporary files) | the render's run: pandoc, the Playwright CLI, tool lookup | waits with the draw.io export (owner, 2026-12-17; the milestone is an owner question) |

Departures in PR 5b, for the owner to accept (renamed, stricter or deferred):

- evidence attach, build and complete are library functions (D-51): `evidence_attach`, `evidence_build`,
  `evidence_complete` (gate verify's `evidence-complete`), and the render's `record_solution_render`. Hints that named
  `harness evidence build`, `harness evidence attach` or `harness docs render` are dropped; the text stays.
- A regulated evidence build refuses naming M13 (the audit store and `auditRefs`); evidence-complete fails a pack with
  well-formed auditRefs naming M13 (the shipped log and the store), D-52. The MCP list waits for M06's tool-call
  records with a warning. A delivery node's image scans (Trivy JSON) are M10's, so security fails there naming M10.
- `versions.harness` is the installed sdlc-state's version. An acceptance's `ref` is `PR #<n>`: `PullRequest` has no
  URL (D-50). A post-merge branch builds no evidence.
- A boolean SARIF `security-severity` is not a score (the level decides); upstream's `Number(true)` counts it as low.
- `models` is empty, as upstream's build leaves it; models and cost come from run records, written from PR 6b, whose
  model and cost fields M06 fills.
- `record_solution_render` is the record half of the command map's `docs_render` typed tool, which will wrap it.
- `tddCommits` reads a report up to 16 MiB (the harness's read cap), where upstream's cap is 20 MB.
- Beyond upstream (rule 19): reports, requirements.md and the register are read through `read_regular` (no link); the
  render's record refuses a link at any folder above its records and removes only record files.
- The extended fixture's freeze record, the change's `feature.platform` and the enabled plugins follow this repository's
  fixtures; the expected values that depend on them are noted in each test.

## PR 5c: trace build

DEV-213, DEV-214, DEV-230, DEV-231 and DEV-232 are upstream's (`docs/conformance/deviations.md` at 21adf8c).

| Case | What | Here |
| --- | --- | --- |
| trace 87, 130 (library half), 162 (missing requirements), 172 | the traceability: criteria to tests and code, a requirement without criteria, the refusals | ported (`test_trace_build.py`); 130's printing has no command here (trace build is the `trace_build` typed tool, M06, D-51) |
| trace 138, 162 (unreadable report) | results from a report; a report it cannot read is refused | ported (`test_trace_results.py`) |
| trace-review 43, 58, 81, 91, 108, 120, 130, 151 | code mapping, unmapped hunks and their classes | ported (`test_trace_build.py`) |
| trace-review 171, 195 | a report directory; a report path relative to where it runs | ported (`test_trace_results.py`; `cwd` is the command's working directory) |
| trace-rereview 75 (refusal), 84, 99, 117, 351, 364, 376, 387, 406 | definition requirements, member annotations, mode changes, empty and binary files | ported (`test_trace_build.py`) |
| trace-rereview 153, 167 | results by IDs in any stack's spelling | ported (`test_trace_results.py`) |
| trace-rereview 263, 419 | a completed node's executor in the evidence; a gateless hand-edited plan refused | ported (`test_evidence_build.py` and `test_plan_complete.py`, its two halves, the node as plan complete leaves it; `test_plan_claim.py`, a RefusedError as every plan write refusal since PR 3, where upstream exits 2; found mapping the trace files) |
| trace-results-runners (all 21) | Surefire, Vitest, Playwright, gotestsum and pytest reports read as each runner writes them | ported (`test_trace_results.py`) |
| trace-templates 60–572 (20 cases) | template titles (`.each`, `$key`, `${x}`) matched as patterns, never a guess | ported (`test_trace_results.py`; 491 and 572's loops are parametrised) |
| trace-templates 638, 713, 747, 775; trace-templates-unit 167 | the counts and `count_lines` | ported (`test_trace_counts.py`); 713's order of count lines before warnings is printing, which has no command here (D-51) |
| trace-templates-unit 15–209 (13 cases) | `tests_in`, `each_title`, `template_of` and their bounded matching | ported (`test_trace_titles.py`) |
| trace-counts-defs 16, 20, 31, 37 | the validator reports trace build's counts and never counts with the shell | ported (`sdlc_core/tests/test_definitions.py`; the definitions already carry the wording) |
| conformance 1410, 1421 | each Playwright project's outcome and `tests.requiredProjects` | ported through trace build (`test_conformance.py`) |

Departures in PR 5c, for the owner to accept (renamed, stricter or deferred):

- trace build is a library function (D-51): `trace_build(root, change, out=, results=, cwd=)` returns the traceability,
  the warnings and the counts; the `trace_build` typed tool over it is M06's. Upstream's printing (count lines, then
  `warning:` lines, `--json`) has no command here: trace build is not an `sdlc` command.
- The diff and files are read untrimmed as bytes (`safe_git_bytes`, `--no-ext-diff`, `--no-textconv`,
  `--no-relative`, explicit prefixes), so line numbers stay exact; upstream trims `git`'s output. Each read is bounded
  at 64 MiB, upstream's buffer: the diff and the tree listing fail closed past it; a file at HEAD past it reads as
  absent, as upstream's catch leaves it.
- A report is read up to 16 MiB (the harness's read cap; upstream reads any size), regular files only.
- JavaScript's `\w`, `\d`, `\b` (ASCII), `\s` (Unicode) and `.` are spelled out; scan budgets count code points
  where upstream counts UTF-16 units.
- A character reference past U+10FFFF or a surrogate is kept as written: upstream's `String.fromCodePoint` throws past
  U+10FFFF and gives a lone surrogate, which UTF-8 cannot write.
- Kept from upstream, for the owner: reading a report's `<testcase>` elements takes time quadratic in the unclosed
  `<testcase` tags it holds (upstream's pattern, slower in Python); the 16 MiB cap bounds its bytes, not its time.

## PR 6a: audit chain and memory audit log

Owner, 2026-12-17: PR 6 splits into 6a (audit chain, `audit verify`, memory audit log) and 6b (run records, after a
small version-2 run-record schema proposed there); the per-run writer and evidence's MCP list come with M06's policy
plugin; shipping, watermarks and `--shipped` with M13. `audit verify` is a library function here (`audit_verify`);
the `sdlc audit verify` command is PR 8a's (D-51, `sdlc_cli/tests/test_cli.py`). Upstream's records come from its audit-log hook: the fixtures in
`tests/fixtures/audit/` are chains that hook (`plugins/sdlc-core/hooks/bin/audit-log.js` at `21adf8c`) wrote.

| Case | What | Here |
| --- | --- | --- |
| audit 34, 41, 56 | an intact hook chain passes; a modified, removed or reordered record is named; nothing recorded passes | ported (`test_audit.py`) |
| audit 65, 87, 97 | a line that is no JSON object; a work tree reads the main checkout's log; checking goes on after a broken line | ported (`test_audit.py`) |
| audit 73 | the hook and the CLI agree on a checkout's squad session | ported (`test_audit.py`, with the cache the hook wrote) |
| audit 79 | init git-ignores `.harness/audit/` | ported (PR 8a: `sdlc_state/tests/test_init.py`, `sdlc_cli/tests/test_cli.py`) |
| m13-edges 222, 308, 361 | a CLI decision is never appended to a broken chain; verify and append stay linear | ported (`test_audit.py`) |
| m13-edges 379 (verify half) | a record nested 200,000 deep is unreadable, never a crash | ported (`test_audit.py`); its ship, refs and store halves are M13's |
| m13-edges 138 | a watermark that is not one; a chain changed after shipping | M13; until then any watermark fails verify naming M13 (`test_audit.py`) |
| m13-edges 156, 200, 235, 276 | the store's records, a relinked stored chain, refs of a broken or short-shipped chain, a cut download | M13 (ship, the store, `auditRefs`) |
| m13-edges 450, 522, 544, 565 | the audit store reader: settings, transport, pagination, size caps | M13 (the store) |
| m13-edges 334 | `sarifScans` reads many results against many rules in linear time | ported (`test_evidence_sarif.py`) |
| audit-ship 116, 135, 143, 160, 174, 193, 203, 226, 237, 251, 281 | `audit ship` and `audit verify --shipped` | M13 |
| mcp-usage 31, 56 | the MCP servers a change used, from its tool-call records | M06 (owner, 2026-12-17: the policy plugin names the calls) |

New tests (`test_memory_audit.py`; `21adf8c` has no long-term memory): a deletion is recorded on the state branch,
never in a working tree, naming the maintainer, the agent role, the time and the entry's SHA-256; records chain and
`audit_verify` checks the log; a tampered log fails verify and refuses the next record; a malformed deletion is refused
before anything is written; with origin, each writer chains on the tip origin holds; no state branch or config refuses;
a log too large to read fails verify.

Departures in PR 6a, for the owner to accept (stricter, or deferred):

- The memory audit log is one chain per repository, `.harness/audit/memory/deletions.jsonl` on its state branch
  (owner, 2026-12-17), records `{seq, at, event: "memory-delete", maintainer, agent, entrySha256, prevHash, hash}`;
  `audit_verify` reads it as this checkout last fetched the state branch, up to 8 MiB: a bigger log fails verify and
  refuses the next deletion. Records are about 250 bytes, so that is some 30,000 deletions; a later PR can raise it.
- Any shipping watermark (`<chain>.jsonl.shipped.json`) fails verify naming M13, where upstream checks it against the
  chain (D-52).
- JSON that Python reads but `JSON.parse` does not (`NaN`, `Infinity`) is no record, nor is a number past float range
  (`1e400`, which `JSON.parse` reads as `Infinity` and writes back as `null`); a `seq` that is `true` or `1.0` is not
  seq 1; bytes that are not UTF-8 are replaced, as Node's decoder does, and reported, never raised.
- A record is hashed as `JSON.stringify` writes the strings and integers the hook's records hold; a float is written
  as Python writes it (`1e-05`, `2.0`) and integer-like keys keep their order, where JavaScript writes `0.00001`, `2`
  and moves those keys first. The hook writes neither; a CLI record with a float verifies here, not in upstream.
- A folder below `.harness/audit/` that cannot be read fails verify, as Node's recursive read throws there.
- `audit_verify` finds the checkout's config and state branch from any subfolder of it.
- Verify's messages show a chain's file names and a `seq` value with each non-printing character as `\uXXXX`
  (upstream prints them as they are): a hand-edited chain never drives the terminal.
- `append_cli_audit` refuses an event that is not one lowercase name (it becomes a file name) and fields naming `seq`,
  `prevHash` or `hash`; it starts a new line after a last record without its newline, as the hook does; it refuses a
  linked `.harness/audit`, `cli/` or chain file, which verify would never read (upstream appends through a link). Its
  first caller, plan budget, is M13's.
- A chain behind a symbolic link (a linked file, or a linked `.harness/audit`) is not read, as upstream skips a linked
  file.

## PR 6b: run records

Owner, 2026-12-17: the run record becomes version 2 with the node run's fields the plan write fills (schemaVersion,
runId, changeId, node, agent, attempt, status and startedAt required; endedAt, durationMs, profile and executor
optional); M06 adds the agent runs, models, tokens and cost with their source under its run-record change (REQ-OBS-002;
spec PR #22, not merged), and SDD §8's other start fields (definitions commit, model alias, Strands version, policy
bundle hash) with its worker. Version 1 had no writer, so version 2 replaces it: `core_oracle.py`'s `_run_record_version_2` applies it to the
carried schema, and the carried `run.json` example is superseded. `21adf8c` has no run-record writer or reader, so
there is no upstream case to port: the writer is built from carried SH-10 §9.2 and SH-02 §2 (D-52).

New tests (`test_run_records.py`; `test_schemas.py` for version 2): a claim writes `runs/<run-id>.json` (running, its
attempt the node's attempts plus one) in the claim's commit; the same run claiming again keeps its record; complete
ends the claim's run as succeeded, with or without `run_id`, and a node completed without a claim writes none;
release ends it as released; the claim after an expired lease ends the old run as expired at the lease's end; a failed
review leaves the run going and the last one ends it as failed; a run ID that is not one path segment is refused at
claim, and an expired claim's at the next claim; a run that has ended, or runs another node, never claims again; a
linked `runs/` is never written through; a record that is invalid, another run's, or holds a start time Python cannot
read is written again from the claim; a claim without a start time ends without a record; a refused plan write leaves
the record as it was; a clock behind the claim gives a zero duration; a record that would be invalid is never written,
nor is one for a refused claim. After review: a running node without a claim (a failed review of a node completed
without one) is claimed with no run to end; a commit that fails after staging leaves nothing staged; a valid record of
another run or node is never carried on or overwritten; a refused complete, blocking review or takeover leaves the
record as it was; a race's loser leaves no record; a folder where the record goes is refused; a lease Python cannot
read ends its run at the takeover.

Departures in PR 6b, for the owner to accept (stricter, or new):

- Owner, 2026-12-17: a node blocked after its last attempt ends its run as `failed` (the carried design names only
  complete, release and the claim after an expired lease); `attempt` is the node's attempts when the run claimed plus
  one, unchanged by a failed review that lets the run go on.
- A run ID is one path segment (`[A-Za-z0-9][A-Za-z0-9._-]{0,127}`), checked at claim, where upstream takes any string;
  an empty `run_id` is refused, where the claim used to generate one. A hand-edited expired claim whose run ID is not
  one refuses the next claim, naming plan.json.
- A run ID whose record has ended, or that runs another node, refuses the claim; a valid record that is not this
  run's running record on this node refuses complete, release and the takeover too: a valid record is never
  overwritten. An invalid one (or one whose start time Python cannot read) is written again from the claim; a folder,
  or a file over 64 KiB, where the record goes refuses the write.
- Complete, release and a blocking review refuse a claim whose run ID is not one path segment, as the next claim does.
- A record written again from the claim after failed reviews takes the attempt under review (the node's attempts plus
  one), as its claim-time attempt is lost with it.
- Run IDs differing only in case share one file on a case-insensitive file system (macOS): the second claim is refused
  as that file's run.
- A plan write whose commit fails after staging unstages every path it took, not only plan.json (the verdict moves of
  plan complete were left staged before).
- An expired run ends at its lease's end (`leaseUntil`), or the takeover's time when the lease cannot be read.
- A claim taken before run records (no `claimedAt`) ends without a record, rather than one with an invented start.
- `complete` and `release` take `now`, as `claim` and `heartbeat` do.
- `test_plan_claim.py`'s and `test_plan_complete.py`'s path lists gain the run record their commits now carry; each
  still asserts that staged work and outputs outside the repository are never committed.

## PR 7a: three-level branching, the plan model, claim and awaiting-merge (branches.test.ts)

Owner, 2026-12-18: PR 7 is three PRs. 7a: the plan model, the claim's phase and node branches, phase waits,
awaiting-merge, the per-checkout write lock, plan md and abandon. 7b: reopen's three-level forms. 7c: gate record on
node and phase PRs and gate verify's `branching` check. Claim cuts, pushes and records branches only: a node's
worktree is the worker's, in its run's own git directory (M07, SDD §6.1 step 3; the command map withdraws `plan
worktree` and `state commit`). Three-level is opt in through plan create's `branching` until PR 8 makes it a greenfield
plan's default. Merging node and phase PRs is merge_request's (PR 8): the tests write a merged phase by hand.
`sdlc_state.branching` ports `branching.ts` (names, `phaseWaits`, `tipOf`, `cutOnce`, `ensureBranch`, `cutForClaim`,
`forkNotes`, `withWriteLock`) and `plan-dag.ts`'s `nodeCheckout` and `notRefs`.

| Line | Case | Status |
|------|------|--------|
| 140 | plan create writes branching three-level, every writer node on isolation worktree | ported (`test_branches.py`) |
| 156 | three-level by default; `--branching three-level` accepted; another model refused | the option and the refusal ported (`test_branches.py`, `test_plan_create.py`); the default is PR 8's; `feature start` M06 |
| 205 | plan validate rejects a three-level writer node without isolation worktree | ported (`test_branches.py`) |
| 225 | the schema takes phases, pr, a node's branch and pr, and awaiting-merge | ported (`sdlc_core/tests/test_plan.py`) |
| 251 | plan extend: writer nodes get worktree; phase 8 between build and verify | ported (`test_branches.py`) |
| 282 | a plan without branching is extended with phase 8 before verify too | ported (`test_plan_extend.py::test_adds_design_test_first_build_verify_release_and_docs_nodes`: no `branching`, and every phase 6 node after the last docs node) |
| 295 | done-when: a two-node change's phase and node branches pushed by claims alone | ported, branches only (`test_branches.py`: no `.harness/worktrees/`, M07) |
| 338 | claims racing from two clones cut the phase once and record both nodes | ported (threads) |
| 359 | a claim whose plan write lost a race reuses the branches it pushed | ported |
| 382 | a node waits for a cross-phase writer parent's phase PR, then its phase is cut after the merge | ported (plan md's files committed by the state library: 7c) |
| 440 | a phase cut before a cross-phase parent merged: claimed from the phase tip, told to merge | ported (`claim(notes=...)`; plan md's files committed by the state library, as 382) |
| 490 | reads only the exact branch on origin | ported |
| 502 | a plan without branching keeps the earlier model | ported |
| 512 | without a remote the branches are cut locally | ported |
| 525–563 | `harness plan worktree` | not carried: withdrawn (command map); the worker prepares worktrees (M07) |
| 584–626 | `harness state commit`, a state write in a node worktree | not carried: withdrawn (command map); worktrees M07 |
| 638 | a gate verdict a three-level change records is committed by the CLI | ported in PR 7c (its section below) |
| 669 | one writer at a time per checkout | ported |
| 681 | plan md never rewrites a claimed node's plan file | ported (its commit of the files: 7c) |
| 781 | awaiting-merge: gates pass, no lease, dependants wait | ported, with the run record ended as succeeded |
| 801–1059 | three-level reopen (`-r<k>`, `--conflict`, `--refreeze`, the draft run's turns) | ported in PR 7b (its section below); the draft run's worktree turns M07 |
| 1073 | a node waits when a human-gate parent's writer parent's phase has not merged (Q5) | ported |
| 1135 | state-writing commands refuse in a node worktree | M07 (node worktrees are the worker's) |
| 1158, 1174 | evidence attached and a verdict recorded from a node worktree, committed on the change branch | the commit on the change branch ported in PR 7c (as 638); from a node worktree: M07 |
| 1208 | state commit refuses a missing path and a claimed node's plan file | not carried: `state commit` withdrawn (command map) |
| 1225 | a recorded phase branch gone from origin is refused, never cut again | ported |
| 1238 | a copilot-cloud claim cuts the phase branch only | dropped in PR 7c (owner, 2026-12-18: the Copilot surfaces are withdrawn, D-01, as plan-md 971); the plan schema's `copilot-cloud` executor value is kept (a public schema), and such a claim gets a node branch like any other |
| 1248 | plan worktree refuses a lapsed claim | not carried (`plan worktree` withdrawn) |
| 1266 | the change PR waits for the docs nodes | PR 8 (the post-merge rules, with merge_request) |
| 1279 | a stale write lock is taken over by one writer | ported, with writers that never overlap, a live lock refused after the wait, the re-entrant lock and a lock with no readable pid (new) |
| 1292 | branch and state git calls under a hostile config | claim's half and the node checkout complete reads ported (`test_branches.py::test_claim_and_node_checkout_run_none_of_the_checkouts_hooks_or_its_fsmonitor`; it plants hooks and fsmonitor only, which plain `git()` also turns off: the node checkout's other safe options (attributes file, system config, replace objects) are untested, critic R2-2); reopen's half ported in PR 7b (`test_reopen_runs_none_of_the_checkouts_hooks`); plan worktree and state commit not carried |
| 1336, 1384 | the orchestrator's bashAllow | not carried: the commands are typed tools (D-51), M06 |
| 1352–1362 | the node-worktree hook's lock | M07 (the worker) |
| 1398 | plan complete refuses a node branch's commit with no Harness-Node line | ported |

New tests (`test_branches.py`, `test_plan_create.py`, `test_plan_extend.py`): a brownfield plan has no branching by
default and refuses three-level, writing nothing (plan-create.test.ts 463, 481: upstream's refusal; three-level
brownfield came later upstream); a phase without a phase branch is refused, naming the fix; complete reads the node
branch, so a review of an earlier head does not cover later outputs; a node branch missing on origin refuses complete;
an own-phase parent not merged, or with no merged head recorded, refuses the claim; a cross-phase head recorded but not
on the change branch refuses it; abandon lists the phase and node branches; delivery-node.test.ts 361 and 368 and
conformance.test.ts 1619's three-level half.

After review (round 1): pr-levels-edges.test.ts 536 (a build node's window is its node branch's own commits) and 413
(a red commit is read on the node branch; its `gate verify --node` half is PR 8's, with merge_request); a three-level
build node refused through plan complete for code before its plan; a recorded node branch gone from origin; a push
origin refuses for another reason, raised with nothing written; check_branch's refusal; the node checkout without a node branch;
the claim that lost the phase cut told to merge; the lock's edges (1279's row); 1292's claim half.

Other upstream files with three-level cases, by file (each later PR adds its rows):

| File | Where |
|------|-------|
| `branching-optin.test.ts` | 59 (another model refused) ported (`test_plan_create.py`); 21, 42 (the default for `feature start` and intake): PR 8, M06, M13 |
| `pr-levels-edges.test.ts` | 413 and 536 ported (7a); 74 (outputs left uncommitted in the node worktree) M07, complete reading the node branch being rows 781 and 1398's; 34 (`pr open`) M06 (`pr_open`); 97, 307 (reviews and gates on node and phase PRs) ported in 7c; 116 (`pr open --node` rendering the architecture from a node worktree) M06 (`pr_open`) and M07, with the render's run; 234, 403 (the `branching` check) ported in 7c; 141, 175, 208, 349, 374, 449 (merge_request, `gate verify --phase`) ported in PR 8b; 254 (a node merged into an unmerged phase is not read as reopened) ported in PR 8c; 470 (a re-freeze amending the architecture: its critic's review of the draft head) its head half ported in 7c, its verify half in 8b, its merge refusal in PR 8c, its `--refreeze` step ported (branches 965) |
| `pr-levels.test.ts` | 394 (the `branching` check) ported in 7c; 418 (`gate verify --node` of a node commit without its trailer) ported in PR 8b, as 413's half; 479 (the re-freeze's approval on the p2-spec-s1 PR) its approval half ported in 7c, its node PR's merge in 8b, its freeze half in PR 8c, its `--refreeze` step ported (branches 965); 345 (a reopen opens a change marked complete) ported in 7b, its merge half in 8b; the merges at each level and waiting PRs ported in PR 8b (its section below), `pr open` M06 |
| `delivery-three-level.test.ts`, `delivery-levels.test.ts` | 82 (a writer node on worktree in phase 5) and 90 (a claim before plan md refused) ported through delivery-node 361/368 and the claim's plan-file refusal; the delivery node's three-level plan ported (delivery-node 361, 368); its checks, report and delivery-valid M10; delivery-levels 124's and delivery-three-level 169's `--conflict` reopen of a build node on an open p5-build with no PR ported in 7b (`test_conflict_cuts_…[no-pr-yet]`), their delivery node going back to pending M10; `pr open` M06 |
| `three-level-flows.test.ts`, `three-level-after-merge.test.ts` | PR 8c's section: flow 84 ported; 97 deferred to M13 and 285 to M07 (owner, 2026-12-22); three-level-after-merge's waiting half ported, and its claim refused once merged |
| `three-level-jira.test.ts` | M13 (Jira) |
| `three-level-stamp.test.ts`, `worktree-sessions.test.ts` | M07 (node worktrees); gate record's session records are `test_gate_sessions.py`'s |
| `cloud-node.test.ts`, `dispatch-three-level.test.ts` | not carried: the Copilot surfaces are withdrawn (D-01) |

Files that mention branching only through `earlier-model.ts` run on the earlier model and are mapped with their own
subject.

Departures in PR 7a, for the owner to accept:

- Complete reads a three-level writer node in a detached checkout of its pushed node branch, made with the safe git
  options in a temporary folder and removed afterwards, as upstream reads a cloud agent's node; its coverage,
  attestation, plan file, layout lint and untagged-commit checks read that head. The verdicts and the change's state
  stay in the main checkout. `git worktree prune` runs only when the checkout could not be removed, so another
  worktree's registration is dropped only then, and only if its folder is missing (critic R2-5).
- The lock is upstream's (a folder in the git common directory holding the writer's pid, taken over when the pid is
  gone or after 5 s with none, 120 s of waiting). New: one waiter at a time takes a stale lock over, under an `flock`
  on `harness-state-write.lock.takeover` (it judges the lock stale again there), so two waiters never both take it
  over (critic F-2); the stale path keeps the wait's limit; a pid out of range is no pid; an error signalling the
  holder other than "no such process" counts it as alive.
- A three-level writer node with no node branch recorded (a copilot-cloud node) is refused by complete; upstream read
  it through its PR's head (`cloudCheckout`), which a dispatch records (withdrawn, D-01).
- plan md's claimed-node skip leaves out upstream's `repo === undefined` condition: a node of another repository
  comes with multi-repo changes (M16).
- A claim that loses the phase cut to another claim takes its fork notes from the cut it branches from (critic F-5);
  upstream's were read on the claim's own head. The notes reach `notes` only once the claim is written.
- A pushed branch whose remote-tracking ref cannot be set is not an error (a later fetch sets it); `tip_of` returns
  the tip it fetched.
- Not changed, listed (critic F-7, inherited): a same-run renewal or a takeover of a running node whose phase has
  merged meanwhile cuts a new `-r<k>` round of the phase. 7b's reopen cuts rounds only by its own rules (upstream's), so
  this stays for the owner.
- Git keeps the person's own config for the branch pushes (D-50), so commits are signed when theirs are; upstream's
  three-level writes turned signing off.
- A claim's fork notes go to a `notes` list the caller passes (the worker in M07 hands them to the node's agent).
- plan-create.test.ts 463, 481, 506 are ported here: the brownfield refusal and its default, the greenfield option.

## PR 7b: plan reopen in a three-level change (branches.test.ts 800–1059)

Owner, 2026-12-18 (PR 7 split): reopen's three-level forms, node history and their run records. The one typed tool
`plan_reopen` (command map) routes as upstream's CLI did: a writer node of a three-level plan is reopened onto its
branches, any other node keeps the person's form with a reason.

| Upstream | Case | Here |
|------|------|------|
| 801 | an awaiting-merge node goes back to running on its own branch, attempts kept | ported (`test_branches.py`); that the orchestrator runs it is the CLI's (PR 8) |
| 875 | a node whose PR merged works on `-r2` node and phase branches from the change branch's head | ported; its worktree half M07 |
| 913 | `--conflict` cuts the `-r2` node branch from the original phase branch, its PR open | ported, with delivery-levels 124's open cut with no PR yet (parametrized) |
| 931 | a plain reopen refused while the phase PR is open, naming `--conflict` | ported, with nothing pushed, archived or recorded |
| 940 | `--conflict` needs the node's merged work on the open phase branch | ported |
| 952 | `--conflict` refused once the phase merged; a pending node refused | ported |
| 965 | `--refreeze` cuts the spec node's `-s1` phase and node branches; the spec node stays complete | ported; its worktree half M07 |
| 996 | a draft run's worktree turns; a live one refuses another; a released or lapsed one is taken again on the same `-s1` | ported but the worktree turns (M07) |
| 1038 | `--refreeze` before the freeze refused | ported |
| 1045 | a node that is no writer keeps the person's form, with a reason | ported; refused in an agent's run, CI or a Claude Code session: PR 8a (`sdlc_cli/tests/test_cli.py`) |
| 1059 | a plan without branching: a reason required, `--conflict` and `--refreeze` refused | ported |
| 1292 | git calls under a hostile config: reopen's half | ported, with `--refreeze` as upstream and the after-merge cut too, the commit hooks, and a positive control |

New tests: a complete writer node whose PR's merge is not recorded is refused; a lapsed draft claim taken over by
`--refreeze` ends its run as expired; the spec node's merged PR moves to its history once (a joined draft adds nothing);
an open `-s<n>` cut makes the spec's dependants of another phase wait (upstream's `phaseWaits` reads every cut, a
re-freeze's too); a node reopened after its phase merged completes again from its `-r2` branch (complete's window
starts at the `-r2` phase cut); `--conflict` with `--refreeze` refused; release of a draft run (996's release half,
with its run record ended as released).

Departures:
- The person's form and the branch form are one library function, `reopen`, as the command map's one typed tool:
  upstream's CLI chose between `reopenNode` and `reopenBranches`. A three-level writer node never takes the person's
  form, so its recorded `branch` and `pr` are never left on a pending node.
- Upstream's lease on the state branch (`takeLease`/`releaseLease`) is the plan's claim here (PR 3's lease); the
  worktree (`addWorktree`) is the worker's (M07); pausing the delivery node (`pauseDelivery`) comes with delivery
  nodes (M10).
- The run's record is written before the branches are cut, so a run ID that has ended refuses before anything is
  pushed; upstream cut first. A lapsed draft claim the next `--refreeze` takes over ends its run as expired (M04 PR 6's
  rule); upstream overwrote the claim.
- A reopen's run takes the attempt rule of 2026-12-17 (the node's attempts when it claims, plus one): an awaiting-merge
  node reopened spends no attempt, so its run repeats the earlier run's attempt number; a draft run takes the spec
  node's.
- `--conflict` and `--refreeze` together refuse; upstream's CLI took `--refreeze`.
- "run freeze with supersede" names the library call where upstream named `harness freeze --supersede`.
- Abandon refuses while any node holds a live claim, a complete spec node's draft run too (critic F-1). Upstream has
  no abandon code; this follows carried SH-02 §6 ("the entry's `running` or the plan's `claim`") under D-52. Upstream's
  `takeLease` would have put the draft run in the state branch's lease, which the plan's claim replaces here (PR 3).
- The verdict archive's folder is checked before the run's record is written or a branch is pushed, and a verdict move
  that fails puts back the ones before it (critic F-2); upstream raised ENOTDIR from `readdirSync` (in the branch form
  after its cut was pushed).

After review (round 1): abandon refused during a draft run; a verdict history that is no folder refuses both forms
before anything is written; a reopen that lost its plan write reuses its cut and archives, appends and records once
(as 7a's claim, critic F-4); the refusals upstream never tested (an awaiting-merge node with `--conflict`, a spec node
not complete, a draft whose `-s1` merged, an open cut gone from origin on `--conflict` (upstream tests it through
claim, 1225); validator V-4); `--conflict`'s archive and run record.

After review (round 2): the lost-race case also checks that the tree is clean and the commit tracks the archived
verdict and the run's record (critic R2-1); the departures' upstream claims corrected (validator V2-1 to V2-3).

Listed, not changed (critic F-7, as upstream): a draft run cannot renew its lease (renewal takes a running node), and
`freeze` with `supersede` neither drops the spec node's draft claim nor ends its run: the next `--refreeze` waits
until it lapses or is released. What the `-s<n>` phase's merge does with it is merge_request's to port (PR 8).

## PR 7c: gate record on node and phase PRs, the `branching` check, the state library's own commits

Owner, 2026-12-18: one PR. Gate record on a three-level change's node and phase PRs (`pr_levels`: upstream's
`GATE_PHASE`, `gateCuts`, `draftRun`, `writerHead`, `gatePr`, `approvalChange`), binding rule A on a phase PR's
recorded head (`gate_binding._waiting_on_phase`), gate verify's `branching` check (`pr_levels.branching_problems`:
upstream's `branchingProblems`, `phaseHistoryProblems`, `nodeCommitProblems`, `recordedReviewProblems`,
`ownCommitProblem`, `refreezeCopyHolds`, `levelApprovers` for node and phase PRs) and the state library's own commit
and push of a three-level change's state (`plan_write.commit_state`: upstream's `committedState`, the command map's
withdrawn `state commit`): gate record's verdict, plan md's files and evidence attach's copy. The Copilot cloud claim
path 7a ported is dropped (owner: the Copilot surfaces are withdrawn, D-01).

| Upstream | Case | Here |
|------|------|------|
| branches 638 | a verdict a three-level change records is committed and pushed | ported (`test_gate_levels.py`), with plan md's files (a rerun that writes nothing commits nothing) and evidence attach's copy; a plan without branching leaves them for its caller |
| branches 1158, 1174 | evidence attached and a verdict recorded, committed on the change branch | ported as 638; from a node worktree M07 |
| pr-levels-edges 97 | a writer node's review covers its node branch's head; another commit refused | ported (the reviewed commit taken from the node branch on origin; its authors read there) |
| pr-levels-edges 307 | a gate given on a phase PR is refused through `--ref` | ported; its `approvals list` half M06 and M13 |
| pr-levels 479 | the re-freeze's approval on the p2-spec-s1 PR, bound to its recorded head | its approval half ported (the PR the plan records, an approval of another head refused, the verdict committed); the `-s1` phase's merge PR 8 |
| pr-levels-edges 470 | the architecture a re-freeze amends is reviewed at the draft run's head | `writer_head` only ported (upstream records the critic's review with N05's own branch gone); its merge refusal PR 8b (`archReviewProblems` with merge_request) |
| pr-levels 394 | a phase PR merged outside the harness fails `branching` | ported, both arms (no recorded head; recorded but not merged); its `merge --pr` refusal afterwards ported in PR 8b (`test_merge_request.py`) |
| pr-levels-edges 234 | GitHub unreadable fails `branching`; a commit outside the state paths fails it | ported |
| pr-levels-edges 403 | a commit dressed as plan create's that changes the intent fails `branching` | ported: here plan create commits the change's state only (intents are M13's), so no plan create commit is exempt |
| branches 1238 | a copilot-cloud claim cuts the phase branch only | dropped (owner, D-01) |

New tests (`test_gate_levels.py`): rule A on a phase PR's head (its gate node not yet waiting); a gate given on a phase
PR refused when none is open with its head recorded, and on the PR the plan does not record; a node branch gone from
origin refused; the `branching` check's positive control (a change merged through node and phase PRs as
merge_request will merge them passes); a node's commits without its Harness-Node line, touching the change's state or
outside its outputs; a recorded review GitHub does not bear out (not a listed approver, not an approval, another
commit, a merge that is not GitHub's); a commit pushed straight onto a phase branch; freeze's re-freeze commit passing
only as a byte copy of its draft; an origin not on GitHub failing closed. `test_gate_verify.py`'s D-52 stub case now
runs the check.

After review (round 1): a regulated approval given on a phase PR re-read there by gate record and gate verify
(validator M-1); an open cut's head a commit only the cut has, so 479's approval is recorded before its phase merges
(validator M-2); a phase PR recorded but not as merged (394's own arm); a copilot-cloud claim gets its node branch;
commit_state refuses a path it never wrote (upstream's `commitState`); a clean merge of the base passes and one with
content of its own fails (critic F-1, the security review); a merge on a node branch adding a path outside its outputs
fails; an octopus merge fails; a re-freeze whose record names another hash, or whose record is malformed, fails
(F-3, F-5); gate record and plan md off the change branch write nothing (F-2, upstream's `mainCheckoutOnly`, here
`plan_write.on_change_branch`, evidence attach too). After review (round 2): a node branch's merge bringing the
change's state, and an octopus merge on a node branch, fail; evidence attach off the change branch refuses (validator
m-9, n-3); the merge recompute runs no merge driver a `.gitattributes` names and follows none of the verifier's
merge settings (critic F-7). Not tested here, with merge_request (PR 8b): a node or phase PR
merged twice, a phase branch merging an unrecorded head, the 100-review cap, and a re-freeze's `-s<n>` cut walked as a
merged phase.

Departures, for the owner to accept:

- The recorded review of a merged PR counts only an APPROVED review, in every profile (ADR-0004; REQ-GOV-005 here
  withdraws the lite rule): upstream also counted the lite PR author's Comment review whose first line is "Approved"
  (owner decision 23 there), which `pr_approval` never ported either.
- No plan create commit is exempt (upstream's `intentHolds`): our plan create commits `.harness/changes/<id>/` only,
  which is state already.
- No Copilot cloud node's commits are exempt from the Harness-Node line (owner, D-01).
- An origin not on GitHub fails the check (upstream's `repoSlug` refusal, in our words). Messages name merge_request
  (PR 8b) and the state library where upstream named `harness merge`, `harness pr open` and the CLI, and drop hints for
  commands not here yet.
- The state library commits the three writers the owner named. Upstream's `committedState` also committed trace
  build's `traceability.json`, evidence build's pack and the conformance register command's files (and M10's
  delivery verify and M06's pr open): `trace_build` and `evidence_build` here still leave their files for the caller
  in a three-level change (for the owner: wire them as these three, or leave them to the worker, M07).
- Stricter than upstream (critic F-1, the security review): a merge of the base on the change branch must be git's
  clean automatic merge of its parents, with nothing of its own (SH-02 §6: the base arrives only through the CLI's
  merge, a conflict is resolved on a node branch); upstream accepted it on its second parent alone. A merge on a node
  branch is held to the node's outputs and kept out of the change's state for what it changes beyond the automatic
  merge, and an octopus merge there fails; upstream read node branches with `--no-merges`. Two consequences for PR 8b
  and the owner (validator m-7, m-8): merge_request's merges must be made with `git.CLEAN_MERGE`, the options the check
  recomputes them with (attributes from the empty tree, so no merge driver runs; the merge settings given, not the
  person's config); and a coder node
  planned to merge the base and resolve a conflict needs the conflicted files among its outputs, or `branching` fails
  its merge.
- The state library's own commit (`state_only`) skips `check_plan` (critic F-4): upstream's `writeLocked` checked the
  plan on every write, `commitState`'s too, so it refused to commit a verdict while the plan broke a rule. These
  commits never change the plan; plan validate and gate verify still report its problems.
- Listed for the owner (the security review), not changed: the branching check reads node outputs from the plan on the
  change branch, which a state-only commit may change; PR records are re-read from GitHub, outputs are not. Anchoring
  them (to the plan at the freeze, or as each phase merged) would be new design.
- Not changed, listed: `plan_dag`'s lease rule and `node_outputs`' untagged-commit rule still exempt a `copilot-cloud`
  claim (ported before 7c with upstream's cases, `test_plan_claim.py` 308 and `test_node_outputs.py` 514, 522); the
  owner's decision named 7a's claim path only.

## PR 8a: the `sdlc` command and `sdlc init` (D-49, D-50, D-51)

Ported (`sdlc_cli/tests/test_cli.py`, `sdlc_cli/tests/test_gh.py`, `sdlc_state/tests/test_init.py`): the commands of
D-51 (`init`, `plan status`, `plan validate`, `plan md`, `plan reopen`, `plan abandon`, `gate verify`, `audit verify`)
and `gate record --file`, each a thin wrapper over its `sdlc_state` function with upstream's exit codes (0 ok,
1 refused, 2 invalid) and `--json` output (`ok`, `error`, `code`); help with exit 0 and unknown commands and options
with exit 2 (cli 163); `--json` errors (cli 171); the entry point (cli 230, as the `sdlc` console script and
`python -m sdlc_cli`); init's files, gitignore, approvers, integration branch, credentials stripped from the origin
and the re-run that keeps what differs (edges 24, 89, 98; review 97, 133, 159, 179; plan-create 143; audit 79); the
person-only refusals of `plan reopen` (gate-integrity 438, branches 1045); `gate verify`'s ok and ✗ lines, exit 2 and
`--skip-gate` (gate-verify-pending, gates 1258, gate-integrity 186, 473); `audit verify`'s lines.

D-49 (new, no upstream case): the mode comes from the integration branch's protection (the default branch's when
GitHub has no such branch); protected → `github`, with a warning when the prod environment has no required reviewers;
unprotected and public → refused; unprotected and private → `harness-fallback` where the profile allows it, refused in
regulated; a repository GitHub cannot read → refused (fails closed); a `github` block already in the config is checked
against the profile; D-49's refusals before anything is written.
D-50: GitHub is reached through `sdlc_state`'s `GitHub` interface and init's `RepoReads`; `sdlc_cli.gh.GhGitHub` is the
`gh`-backed adapter. Whatever init writes under `.harness/` is written by `sdlc_state.init`.

Departures:
- `harness …` reads `sdlc …`; init takes `--profile`, `--approver`, `--approvers` and `--integration-branch` only:
  no `--plugins`, `--stacks`, `--mode`, `--template`, `--executors`, `--marketplace`, `--channel`, `--models-access`,
  `--create-repo`, `--public`, `--no-workflows` or `--security-block-on`. Edges 89's first run is ported without
  `--plugins`; the plugin list is the fixed greenfield list (sdlc-governance added in regulated).
- Init writes `.harness/config.yaml`, `platform.yaml`, `squads/default.yaml` and `.gitignore`, cuts the integration branch and
  the state branch; it writes no agent rules, settings, workflows, devcontainer, protection or MCP files and makes no
  onboarding commit, push or PR (open questions in the PR). Its text gains an `enforcement:` line; the next steps are
  the one this command leaves.
- D-49's refusals come before any write; upstream wrote its files first. Approvers are checked as `@login`,
  `@org/team` or `jira:` references. A non-GitHub or absent origin writes no `github` block (harness-fallback; refused
  in regulated); an existing `github` block is kept and GitHub is not asked again.
- `plan md` commits only in a three-level change (7c's `commit_state`, as upstream); D-51 says "writes and commits".
- `plan reopen`'s next lines name the library's forms where upstream named withdrawn commands.
- `gate verify` has no `--release` or `--pr` and no D-54 drift check; `audit verify` has no `--shipped`; `plan status`
  has no merged or post-merge lines (`--node`, `--phase` and the waiting lines came in PR 8b).
- Not carried: "nothing ready" (plan-dag-edges 243): D-51 has no `sdlc plan next`.
- origin is read with `git config --get remote.origin.url`, before insteadOf rewrites it (upstream: `git remote get-url`).
- `gate record` is not in D-51's list; it is here because this ledger put `gate record --file` in PR 8
  (gate-integrity 275). Open question for the owner in the PR.

After review (round 1): a `github` block already in the config whose mode the profile does not allow is refused before
anything is written (critic F-1, validator V-1); the default branch is probed only when it is a branch name (upstream's
check, critic F-4); the public-repository refusal names protection this login cannot read (critic F-5, validator V-2);
`gh` times out after 120 s and the read fails closed (critic F-7); branches 1045 through the command on a three-level
change, with a writer node's reopen in an agent's run (critic F-6, validator V-5); `gate record --pr`'s refusal asserted
exactly (validator V-6).

After review (round 2): the regulated refusal and the harness-fallback reason name protection this login cannot
read too (critic R2-1, validator V2-2); the squad file's name corrected here (validator V2-1). Listed, not changed: `plan status`'s reopened and lease-expired labels have no command test
(the library's are tested); some wrong-shape `gh` answers are untested (each raises as the tested ones do).

Progress (PR 8a): the `sdlc` entry point with D-51's commands and `gate record --file`; `sdlc init` with D-49's
mode detection; the `gh` adapter. Left for PR 8b and later: merge_request, `gate verify --node/--phase`, the post-merge
rules, the greenfield default flip and the exit fixture.

## PR 8b: merge_request at each level, merge_base and gate verify --node/--phase (pr-levels, pr-levels-edges)

Ported (`sdlc_state/tests/test_merge_request.py`, `test_merge_levels.py`; `sdlc_cli/tests/test_cli.py`, `test_gh.py`):

| upstream case | what it holds | here |
|---|---|---|
| pr-levels 45, 202 | a node PR merges into its phase branch, a phase PR into the change branch, each only with a listed approver's approval of its head; recorded `{number, head, review}` | ported |
| pr-levels 236, 251 | the requester's approval and the lite author's "Approved" comment | ported inverted: neither counts in harness-fallback mode (ADR-0004, REQ-GOV-005) |
| pr-levels 270 | checks are advisory on node and phase PRs | ported (failed checks hold neither) |
| pr-levels 287 | the change PR needs its required checks green (none, pending, failed); squashed; a re-run, from the change's checkout or the base's, says merged | ported; its `--auto` half not carried (owner 2026-12-21, REQ-GOV-005) (no auto-merge at this level) |
| pr-levels 313 | another approver's outstanding changes requested holds the PR | ported |
| pr-levels 326, 345 | the change PR's earlier refusals: a squad or platform edit, a reopened node not complete; with the plan not marked complete and a phase not merged | ported |
| pr-levels 356 | a PR whose base is not its recorded level's, and one the plan records nowhere, are refused | ported |
| pr-levels 375, 543; edges 449 | `merge --base`: the base merged as the CLI's own merge commit, a conflict refused with nothing kept, the checkout it runs in | ported (`merge_base`) |
| pr-levels 394 | a phase PR merged on GitHub is never recorded | ported |
| pr-levels 418; edges 208, 470 (verify half), 536 | `gate verify --node`/`--phase` | ported |
| pr-levels 441 | `plan status` lists the PRs waiting for a person | ported; its `approvals list` half M06 and M13 |
| pr-levels 479 | the re-freeze draft run's node PR merges into its `-s1` cut and ends its run | its node half ported; its freeze half in PR 8c |
| edges 141, 175, 349, 374 | draft, conflicting, not-yet-computed, closed and unready PRs refused; a crash between GitHub's merge and the record finished by a re-run; a merge outside merge_request never recorded, even with a forged record | ported |

New (no upstream case): a fork's PR, a head GitHub has not caught up with and an unready checkout refused; a local node
branch with work never pushed is kept after the merge (validator of 8b: it was deleted before GitHub's merge); a merge
call that fails with the PR merged is recovered, never recorded unchecked (critic of 8b); an abandoned change's PRs are
refused before GitHub's merge and its level verify fails (critic of 8b, carried SH-02 §6); in harness-fallback mode a
requester that is no GitHub login (a git email, "unknown", none) fails the merge and the phase verify closed (owner
decision 2026-12-21, ADR-0004: upstream excluded the requester in regulated only); a merge GitHub refuses leaves no record; a record of one head does not cover GitHub's merge of another (node
and change PRs: a mutation probe found each guard unheld until then); a writer node's review that names no commit
fails closed; an open cut gone from origin has no head to verify; only phase 7's release-manager node waits for the
change PR's merge; `merge_base` merges the base governance anchors, never plan.json's word; the checks rollup's mapping
(`test_gh`).

Departures:
- `harness merge --pr` is `merge_request`, a library function (D-51): no CLI command. `harness merge --base` is
  `merge_base`. `gate verify --node`/`--phase` is on the `sdlc` command too, refusing `--gate` beside them.
- In harness-fallback mode a level's approval never comes from the requester (ADR-0004); upstream excluded the
  requester only in regulated. Anything but `enforcement: github` on a lite or smart change counts as the fallback.
  No lite author's "Approved" comment counts, so `plan status`'s waiting line does not offer one (`liteApprovalHowTo`
  not carried).
- The merge is GitHub's API (`PUT pulls/<n>/merge` with `sha=`, then the head branch deleted), not `gh pr merge
  --match-head-commit --delete-branch`; the checkout stays on the change branch, so a checked-out base is not brought
  up to date afterwards (not carried).
- Node and phase merges are GitHub's; only `merge_base` makes a merge here, with `git.CLEAN_MERGE` in an empty git
  directory that shares only the repository's objects, so no driver its config, the person's config or
  `info/attributes` names runs (security review of 8b; git 2.56), and a conflict is decided on merge-tree's exit status.
- The change PR's D-33 refusal covers every squad file the base's and the integration branch's platforms list, read fail
  closed; upstream checked the `.harness/squads/` prefix only.
- Checks are the PR's status check rollup (`gh pr view --json statusCheckRollup`), as `checksOf`; D-54's
  `github.checks: none` is the earlier model's and does not apply to a three-level change PR (SH-02 §6).
- Refusals fail closed where upstream read an empty value: a review naming no commit, an open cut gone from origin, a
  node branch not on origin.
- Not carried: node worktrees (M07); repository locks and `mergeOverlaps` (M13); the workflow-scope hint.
- A change PR found merged is recorded on its marker, the head GitHub merged, the plan's PR number and status, and an
  approval read again, as upstream; its whole-change verify is not re-run (the change branch is gone; the marker is a
  local file only the person's checkout writes).

Deferred to PR 8c, with the exit fixture: three-level-flows 84 (a change PR into a release branch), 97 (the regulated
flow: pr-approval from the change PR, a stale approval, the merge) and 285; pr-levels-edges 254 and 470's merge
refusal; pr-levels 479's freeze half. Commit 28254e1's message claims flows 84 and 97 ported: it is corrected here.
PR 8c ported all but flows 97 and 285, which the owner deferred to M13 and M07 (2026-12-22; its section).

Progress (PR 8b): `merge_request` for node → phase, phase → change and change → base; `merge_base`; `gate verify
--node`/`--phase`; the GitHub interface's merge and checks; `plan status`'s waiting PRs. Left for PR 8c: the
two-level change PR merge, the post-merge rules, the greenfield three-level default and the exit fixture (`--auto`
not carried, owner 2026-12-21).

## PR 8c: the two-level change PR, the post-merge rules, the greenfield default and the exit fixture

`merge_request` of a two-level change's PR (`test_merge_change.py`, `test_merge_checks.py`), carried D-54's comparison
of the config with GitHub (`test_checks_drift.py`, `test_gh.py`), carried D-56's post-merge branch
(`test_post_merge.py`), the greenfield default (`test_plan_create.py`) and the M04 exit fixture (`test_m04_exit.py`).
Owner 2026-12-21: one PR; no `--auto` and no auto-merge (frozen REQ-GOV-005: a person's approving review of the head
in every profile); carried D-54 ported here; the branching downgrade read from the plan's history.

| Upstream case | Where |
|---------------|-------|
| merge 401, 570, 735 | ported (`test_a_two_level_change_pr_merges_squashed_once_a_listed_approver_approved_its_head`) |
| merge 410 | its red and pending half ported; its `--auto` halves not carried (REQ-GOV-005) |
| merge 445 | ported with merge-checks 203 |
| merge 462 | not carried: merge_request takes a PR number (D-51), so there is no `--pr` text to parse |
| merge 474, 493 + 721, 506 + 528 + 916, 541 + 802, 557, 696, 786 + 905, 890, 930 | ported (`test_merge_change.py`, by line) |
| merge 520 | its three-level form ported (three-level-flows 84); the two-level base is the plan's, as 506's case shows, with no case of its own |
| merge 592, 762 | not carried: auto-merge (REQ-GOV-005) |
| merge 608 | M13: the regulated fallback fails gate verify first, and regulated gate verify passes only from M13 (D-52) |
| merge 655 | ported as 786's refusal (a change that edits its squad file is refused before any approval is read) |
| merge 670 | ported (`test_the_requester_is_the_state_branchs_never_the_changes_feature_json`) |
| merge 817, 848, 866 | ported (`test_merge_checks.py`; regulated gate verify stubbed, D-52) |
| merge 971, 990, 1041, 1079, 1101, 1141, 1155 | M13: repository locks, the squad's held paths, the footprint and its cap, platform.yaml's repositories |
| merge-checks 148, 167, 180, 203, 267, 277, 298, 354, 377 | ported (`test_merge_checks.py`, by line) |
| merge-checks 227, 248, 312 | not carried: the hand-off to GitHub's auto-merge (REQ-GOV-005) |
| merge-checks 325 | not carried: its `--auto` halves (REQ-GOV-005); its PR URL off github.com, since merge_request takes a number on the GitHub client's repository |
| merge-checks 407 | ported in M03 (`sdlc_core` `test_config_checks.py`: `github.checks: none` is lite only) |
| merge-pending 99, 130, 145, 184 | ported (`test_merge_change.py`) |
| merge-pending 160, 212 | their phase-7 halves ported; their phase-8 halves not carried (phase 8 runs before verify in every plan laid out here, D-56) |
| checks-drift 77, 85, 111, 119, 143 | ported: `test_checks_configured_tells_configured_none_and_unknown_apart` and the workflow count (`test_merge_checks.py`), the reads (`test_gh.py`) |
| checks-drift 153, 166, 183, 398, 409 | not carried: auto-merge's checks (REQ-GOV-005) |
| checks-drift 218, 235, 250, 269, 285, 294, 315, 378, 389, 437 | ported (`test_checks_drift.py`, by line) |
| checks-drift 365 | ported (`test_gh.py`: a plan without rulesets has no rules) |
| checks-drift 425 | ported in 218's case; the fix names the harness's harness-gates.yml template, since `sdlc init` writes no workflows |
| checks-drift-cli 104, 131, 168, 281 | ported (`test_checks_drift.py`, `test_cli.py`) |
| checks-drift-cli 190, 229, 330 | not carried: no `doctor` or `github detect` here |
| checks-drift-cli 314 | not carried: `sdlc init` (PR 8a) writes no workflows and reports no drift |
| checks-drift-cli 360 | ported (`test_records_checks_none_configured_only_where_the_config_declares_it`) |
| post-merge 153, 177 | their release halves ported; 153's phase-8 half not carried (D-56: phase 8 runs before verify) |
| post-merge 185, 795 | not carried: the P2-8 correction of unclaimed docs nodes and its 4000-node walk (no plan laid out here keeps phase 8 after the merge) |
| post-merge 220 | its move ported (486, 818); its claim half ported as a plan write on the base naming `docs/<change>`; its status views on the base (liveCopy) not carried |
| post-merge 309, 333, 414, 486, 542, 580, 596, 613, 644, 818 | ported (`test_post_merge.py`, by line) |
| post-merge 437 | ported (`test_evidence_build.py`, PR 5b) |
| post-merge 520 | not carried: the auto-merge link (REQ-GOV-005) |
| post-merge 666 | ported in two halves, with 486 and 333 |
| post-merge 720 | not carried: merge_request records the PR it merges by number; no PR is found again by branch (no change here merged before D-56) |
| post-merge 737, 752 | not carried: no `doctor` here; `run` is M06's |
| post-merge 764 | not carried: `is_post_merge` excludes a three-level plan, so there is no case to read (owner, 2026-12-22: a merged three-level change's nodes are not claimed; below) |
| post-merge 844 | not carried: gate record's `--gate` note on a claimed docs node |
| plan-create 506 | ported (`test_a_greenfield_plan_is_three_level_by_default`) |
| three-level-flows 84 | ported (`test_a_change_pr_into_a_release_branch_merges_there_squashed`) |
| three-level-flows 97 | M13 (owner, 2026-12-22): the regulated flow needs audit-store shipping (M13) and `pr_ready` marking the change PR (M06) |
| three-level-flows 285 | M07 (owner, 2026-12-22): the docs node's root files need node worktrees (M07) and the `docs-valid` re-check (not placed, D-52; the case waits for both) |
| three-level-after-merge 12 | its waiting half ported (the exit fixture); its release node is not claimed after the merge (owner, 2026-12-22, below) |
| pr-levels-edges 254 | ported (`test_a_node_merged_into_a_phase_not_yet_merged_is_not_read_as_reopened`) |
| pr-levels-edges 470 | its merge refusal ported (`test_a_refreeze_draft_amending_the_architecture_merges_only_after_its_critics_review_of_the_draft_head`) |
| pr-levels 479 | its freeze half ported (`test_a_refreeze_merges_through_its_s1_prs_and_supersede_applies_the_draft`) |

Departures in PR 8c, for the owner to accept (stricter, renamed or deferred):

- A person's approving review of the change PR's head is needed in every profile (upstream's lite merge read none),
  and nothing auto-merges (frozen REQ-GOV-005).
- On the base, the move needs merge_request's own record of the merge: the index entry merged (or ready-for-release,
  released). A PR merged outside merge_request is never recorded or moved there (upstream recorded it).
- The post-merge PR's merge is recorded as the entry's `links` `post-merge-pr` (no schema change). merge_request marks
  the docs plan complete as it marks any two-level change; upstream's last post-merge node completed it.
- gate verify on `docs/<change>`: a branch that is not the anchor's, or a merge commit not held, fails alone; a
  verdict file must hold its own node and gate.
- The branching downgrade reads every version of `plan.json` reachable from the head as its blob, in one
  `cat-file --batch`. The change branch's history is rewritable by a force-push the harness never makes.
- A recovered change PR (found merged with merge_request's own record) now has its gates, nodes, phases, squad edits
  and checks read again at its head before it is recorded. PR 8b's section says its whole-change verify was not re-run;
  8c changed that, and a recovery whose entry records another PR's merge is refused.
- An entry a release moved past `merged` keeps its status when the post-merge PR's merge is recorded. A change PR
  recovered against such an entry would still be written `merged`; M10 and M13, which write those statuses, settle it.
- On `docs/<change>`, gate verify skips conformance-accepted and evidence-complete, as upstream's gates.ts does under
  its post-merge scope, and intent-accepted too (its check is M13's): the merge proved them for the merged change.
- The branching downgrade reads a plan `pr` (the change PR, a three-level field in SH-02's plan) as a three-level
  trace. M06's `pr_open` must not record a two-level change's PR there.
- The cases that test the earlier model's mechanics pin it (`plan_fixtures.earlier_model`, as upstream's
  `earlier-model.ts`).
- A three-level change has no post-merge path (upstream M20e, SH-02 §6 "Nodes after the merge (D-56; a change of the
  earlier model)"). Owner, 2026-12-22: once its index entry says merged (or ready-for-release, released), `claim`
  refuses every node of it, its release-manager node included, before the node's own checks (the exit fixture).
  `plan status` still reads `complete` and `plan next` still lists the node; the checkout stays on the deleted
  change branch (upstream switches to the base).

Progress (PR 8c): the two-level change PR's merge; carried D-54's comparison of the config with GitHub, in gate verify
and before a regulated merge; carried D-56's post-merge branch (the move, the anchor, gate verify there, its PR's
merge); a greenfield plan three-level by default; the M04 exit fixture; no claim of a merged three-level change's nodes.

## PR 8d: node and phase merges from a checkout at origin's change branch (PR 8b's critic minor)

No upstream case: upstream's `merge-levels.ts` does not check this either (a stricter departure, for the owner to
accept). A node or phase PR's verify reads the plan from the checkout, so before it merges one, `merge_request` now
fetches the change branch and refuses unless the checkout's HEAD is origin's: behind it, it would miss a reopen pushed
from another checkout; ahead of it, it would record the merge on work origin does not have. A change branch it cannot
fetch refuses (fails closed). The change PR keeps its own check, the checkout at the PR's head. A PR found merged on
GitHub is recovered without it: once a phase PR merged, origin's change branch is ahead of the checkout.

Left as they are (review minors):

- The window is narrowed, not closed: a reopen pushed between this check and the merge's record is overwritten by
  the record (`write_plan` fast-forwards first). Closing it needs a lease on the change branch (M13's locks).
- Fixed after review: a checkout behind origin was told that a PR another checkout merged and recorded was "merged
  outside merge_request" (to revert a good merge), and that a PR `pr_open` recorded only on origin was "no node, phase
  or change PR". Now, where origin's plan records the PR's merge, or a PR this checkout's plan does not know, it is
  told it is behind and to pull. A recovery's merge is not on origin's plan yet, so recovery is unchanged.

| Case | Where |
|---|---|
| a node PR from a checkout ahead of, then behind, origin's change branch, then one origin no longer has | `test_a_node_pr_merges_only_from_a_checkout_at_origins_change_branch` |
| a phase PR from a checkout ahead of origin's change branch | `test_a_phase_pr_merges_only_from_a_checkout_at_origins_change_branch` |
| a checkout behind a PR origin's plan records, unmerged and merged | `test_a_checkout_behind_a_pr_origins_plan_records_is_told_to_pull_not_to_revert` |
