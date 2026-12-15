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

Not yet carried, with the PR that carries it: the index entry is not checked against `sdlc_core`'s feature model
until PR 2, its first caller, builds it (REQ-STA-001); upstream's 8 MiB bound on a safe read comes with `blobsAt` in
PR 2; commits carry the git identity until the PR whose requirement names another (REQ-STA-003); a counter file that
is absent or unreadable reports "not a positive integer" rather than git's message.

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
| 114 | plan create refuses without init, and without the platform file | later in M04 (PR 2) |
| 126 | plan create reports a git failure (unreachable origin) as refused | later in M04 (PR 2) |
| 136 | plan create refuses an unknown base branch and a template without approvers | later in M04 (PR 2) |
| 155 | slugs titles to at most 40 characters and never empty | later in M04 (PR 2) |
| 163 | prints help with exit 0 and rejects unknown commands and options with exit 2 | later in M04 (PR 8, the `sdlc` command) |
| 170 | detect copes with broken package.json files and broken links | open: `detect` is not in D-51's command list |

## review.test.ts

| Line | Case | Status |
|------|------|--------|
| 30 | checks approvers and templates before allocating an ID | later in M04 (PR 2) |
| 54 | refuses an invalid squad file before allocating | later in M04 (PR 2) |
| 64 | rolls back when the branch cannot be cut: record abandoned, branch removed | later in M04 (PR 2 with `abandonChange`, D-52) |
| 83 | refuses hostile refs from config (three cases) | later in M04 (PR 2) |
| 97 | refuses a --base or --integration-branch that is not a branch name | later in M04 (PR 2) |
| 118 | brownfield DAG: every input is an output of a node it depends on | later in M04 (PR 2) |
| 125 | brownfield DAG: B6 depends on every B5 node | later in M04 (PR 2) |
| 133 | strips credentials from the origin URL before writing platform.yaml | later in M04 (PR 8) |
| 149 | cuts from the up-to-date base even when another clone advanced it | later in M04 (PR 2) |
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
| 32 | allocates CHG-0001, cuts the feature branch from develop, writes a valid greenfield plan | later in M04 (PR 2) |
| 98 | feature start --title is the same as plan create --title | later milestone: M06, the `feature_start` typed tool (D-51, command map) |
| 108 | two clones allocating at the same time get different IDs | ported: `test_state_branch.py` (threads in place of `Promise.all`) |
| 123 | refuses to start from main, by --base or by an integration branch set to main | later in M04 (PR 2) |
| 143 | init refuses main as the integration branch | later in M04 (PR 8) |
| 150 | cuts a fix from a release branch when asked | later in M04 (PR 2) |
| 169 | refuses with uncommitted changes to tracked files | later in M04 (PR 2) |
| 177 | brownfield: phase 0, B1–B7 in order with the SME review before migration nodes | later in M04 (PR 2) |
| 241 | template cases (`it.each`) | later in M04 (PR 2) |
| 307 | --template smoke keeps the --mode value and has a freeze | later in M04 (PR 2) |
| 326 | rejects an unknown template and one that needs brownfield on greenfield | later in M04 (PR 2) |
| 336 | copies the regulated profile; the regulated requester is GITHUB_ACTOR | later in M04 (PR 2) |
| 371 | stores the request's path as the clarify node's input | later in M04 (PR 2; the `feature start` half in M06) |
| 383 | refuses a request path that leaves the repository through a linked parent | later in M04 (PR 2) |
| 397 | refuses a request that is not a committed file on the base | later in M04 (PR 2) |
| 463 | brownfield plans: no branching by default (`it.each`) | later in M04 (PR 7) |
| 481 | brownfield plans with branching (`it.each`) | later in M04 (PR 7) |
| 506 | a greenfield plan is three-level | later in M04 (PR 7) |

## base-safe.test.ts

| Line | Case | Status |
|------|------|--------|
| 15 | blobsAt reads several files in one batch, leaving out missing, oversized and non-file paths | later in M04 (PR 2, with `plan status`, its first reader) |
| 36 | an inherited GIT_DIR does not send the read to another repository | ported: `test_state_branch.py` |
| 46 | the platform's fetch runs none of the repository's hooks | later in M04 (PR 2, with the platform read of `plan create`) |
| 61 | without a remote the local branch is read; a missing one refuses | later in M04 (PR 2) |

## governance-units.test.ts

| Line | Case | Status |
|------|------|--------|
| 9 | requesterGap: names what cannot be compared, and nothing when it can | later in M04 (PR 5) |
| 23 | regulated: jira: owners are contacts; a Jira requester is never comparable | later in M04 (PR 5) |
| 37 | baseCommit refuses an option-like or unknown base; safeGitPaths fails when git does | later in M04 (PR 5, with `gate verify --base`) |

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
