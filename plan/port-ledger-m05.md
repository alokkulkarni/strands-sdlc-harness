# M05 port ledger

What M05 (`sdlc_policy`) ports from sdlc-harness `21adf8c` `packages/hooks-runtime` (587 cases in 66 test files) and
where, and what each PR leaves open (CLAUDE.md rule 11). Ours are under `backend/sdlc_policy/`.

M05 PRs, in order (owner 2026-12-22): **5a** the Cedar compiler and golden bundle, the shell splitter and the engine
core; **5b** the stateful rules of SDD §9.3 with their parity table; **5c** stop rules, interrupts, step 4 by profile
with a fake classifier, the untrusted-data envelope, and the Strands plugin in `sdlc_runtime`.

Of the upstream cases, about 275 test rule logic and carry over as tool-call cases (5b); about 210 test shell-string
forms, which port as deny cases of the splitter or Cedar (5b); about 100 test Claude Code and Copilot payloads and
hosts, which do not port (SDD §9.3: those operations are typed tools now, ADR-0006).

## PR 5a

No upstream case is ported in 5a: it is new code against SDD §9.1, §9.2 and §9.5, with its own tests
(`test_compile.py`, `test_shell.py`, `test_paths.py`, `test_engine.py`). The bundle is pinned by golden files in
`backend/sdlc_policy/tests/data/golden/`; regenerate with `uv run python -m sdlc_policy.compile
backend/sdlc_policy/tests/data/golden`.

Owner decisions (2026-12-22), where the spec is silent:

- **Grep and Glob** (SDD §6.2 "run as read-only shell commands", no command named): every agent is granted `grep`,
  `find` and `ls`; find's `-exec`, `-execdir`, `-ok`, `-okdir`, `-delete`, `-fprint`, `-fprint0`, `-fprintf` and
  `-fls` are forbidden; no `rg` (its `--pre` runs a program).
- **`retrieve_context` and `search_memory`**, Strands defaults that §9.2's default list does not name, are granted.
- **Time budget** (REQ-POL-006 names none): 50 ms for steps 1–3, an engine parameter. 5b review (owner
  2026-12-22): a `commit` or `push`, whose rules read git, gets 2 s of its own (`git_budget`); every other decision
  keeps 50 ms. A commit's text is capped at 1 MiB in all. A write's secret scan runs inside the 50 ms budget, so a
  write of several hundred KB can run past it and deny (failing closed; no test pins the size).
- **MCP environments** are checked by 5b's `mcp-allowlist`, not Cedar: no `environment` context key, no re-freeze.
- **drawio-architect's `xvfb-run`** is narrowed to `xvfb-run drawio` in its definition (`xvfb-run` runs the
  program it is given).
- **Read-only agents' typed writes follow the command map** (the critic found the two frozen documents disagree).
  SDD §6.2 says `readOnly` "writes to the change only through `record_verdict`"; the command map grants
  critic `record_gate`, validator `record_gate`, `conformance_build` and `trace_build`, and security-reviewer
  `record_gate`, `evidence_attach` and `delivery_verify`. The bundle follows the command map; the conflict stays
  recorded here until a re-freeze settles one of the two.
- **Read-only shell writes** (from the security review): a read-only agent's shell line that writes a file (`>`,
  `>>`, `--output`) is denied by the engine before Cedar, rule `read-only-shell-write`.

Read from the spec without a question: a writer's `git ` becomes the typed `commit` and `push` and the reads SDD §6
names (`git status`, `diff`, `log`, `show`); the bundle is a library compile, a committed golden and a drift test,
with no new `sdlc` command (ADR-0008); the shell splitter is in 5a, because without it `git log && git push` would
be decided on its first command.

Found and handled:

- cedarpy 4.12.2 returns `Allow` with an error in its diagnostics when a forbid reads a missing context key or the
  principal has no entity. The engine allows only when there is no error, and always passes the schema, which
  refuses a request missing a context key (`test_a_context_key_the_engine_does_not_fill_denies`); a forbid that
  errors denies even when a permit matched (`test_a_forbid_that_errors_denies_even_when_a_permit_matched`).
- The compiler reuses `sdlc_core`'s agent and `mcp-access` validation, so its errors read as theirs.
- From the commit security reviews: a shell forbid matches when each of its words appears anywhere in the command,
  so neither a granted wrapper's plain argv (`xvfb-run git push`) nor git's global options (`git -C . push`) carry a
  forbidden command past it (what a shell the wrapper runs expands, `sh -c 'git${IFS}push'`, is the sandbox's: see
  general-purpose runtimes below) (it may deny a command that only mentions the words, such as `git log --grep push`); every suffix
  of a short-option word is a path (`-rf/etc/passwd`); `>&1x` is refused (bash writes a file `1x`); every prefix of
  `--output` is a write (git takes abbreviated long options); an unprintable character other than tab and newline,
  and an unquoted `~` after `=` or `:`, make a line unreadable; a trailing `;` is refused; a `--name:value` option
  (dotnet) names a path, and an output for `--output`.
- From the validator: a decision record keeps no reason text, which quotes the call (SDD §9.5, carried SH-10
  §9.4); the deny's reason goes to the agent only. An allow's record names the sorted grants behind it
  (REQ-POL-007).

Open, for 5b or the owner:

- **Arguments Cedar cannot narrow.** Cedar reads no arguments (M01 S-07), so a typed-tool entry narrower than its
  command is granted the whole tool; the manifest's `report` lists each one. Among them: security-reviewer's
  `harness delivery verify --build-only` (`delivery_verify`), the orchestrator's and mcp-engineer's
  `harness evidence attach --kind …` (`evidence_attach`), and `harness re rules candidates|validate|review|confirm`
  (`rules_register`). 5b, or each typed tool's input schema in M06, narrows them; the gate-ownership rule for
  `record_gate` and `record_verdict` (REQ-POL-003, `gates.produces`) is 5b.
- **Typed tools no carried command grants**: `await_nodes` and `ask_clarifications` (SDD §7, orchestrator). They
  have no `bashAllow` source; M06 places them, or the owner grants them.
- `harness mcp` (mcp-engineer) maps to `mcp_*` registry tools that do not exist yet (carried REQ-MCP-006).
- Scanner report flags (semgrep, trivy, syft and gitleaks options that name an output file) are not among the
  read-only shell writes; the read-only worktree mount (SDD §6.2) stops them.
- **General-purpose runtimes** granted by the carried definitions (`node`, `npx`, `xvfb-run`, `dotnet`, build tools)
  can run anything their arguments say (`node -e "…"`); Cedar grants the program, not what it runs. The sandbox
  (no credentials, read-only git directory, the egress proxy) is the control there, as in sdlc-harness.
- `destination` is filled for `web_fetch` but no policy reads it: no governance file lists per-agent destinations,
  and the egress proxy enforces the web route (SDD §9.6).
- **REQ-POL-002's per-agent writable paths and network destinations** have no source in `definitions/` or
  `governance/`; 5a compiles the worktree, credential and `.git` path forbids only. The owner rules on both before
  M05 closes.
- The time budget is measured after the decision returns: an allow over its budget denies, but a hung rule is not
  interrupted. Bounded in 5b: git reads have their own 2 s budget (above), and each git call is stopped after 10 s. A commit
  makes a handful of git calls, so a hung one can hold the decision past 2 s before it returns and denies. The
  injected readers (plan, squad, platform, change records) have no bound here; M06's worker supplies them from what
  it already holds.
- `forbid/path/outside-worktree` covers reads as well as writes, so `read /tmp/x` and `grep /api/v1 src` (a pattern
  starting with `/` reads as a path) deny. That fails closed; 5b's `checkout-scope` parity cases should not add it
  again.
- A Cedar evaluation error names the policy's positional id (`policy128`), not its `@id`: cedarpy maps only the
  policies that decided. The reason goes to the agent only, never the record.
- The engine caches each run's principal and never evicts it; 5c's plugin drops the entry when the run ends.

Left for M06 (REQ-POL-001, -007, REQ-QA-002, REQ-AGT-003): the hash chain and `sdlc audit verify`, the bundle hash
in the run record, and a golden file for each built agent configuration. 5c adds the Strands plugin and its
enumeration of built tools (REQ-POL-001).

## PR 5b
- **Forbids at every separator** (security review of 58c9f38): a shell command is asked of Cedar a second time with
  every character outside `[A-Za-z0-9_.-]` made a space (`--call='x;git push'` → `call x git push`). Only a forbid
  in that answer counts, so it can deny and never allow. It replaces 5a's `=`/`/` glue clauses; §9.2's context keys
  are unchanged.
- **Paths inside a word**: every run of `[A-Za-z0-9_.+/@-]` inside a word, and each piece after an `@`, is a path
  candidate, so `--call='cat /etc/passwd'` and `node -e 'x("/etc/x")'` meet the path forbids. An option also keeps its
  whole value after the first `=` or `:`. Every character that ends a run also ends a word for the forbids' second
  request. Runs do not overlap, so the work is linear without a cap.
- **URLs**: only the `//host` of an `http:` or `https:` URL is not a path. The scheme must start the word or follow
  `=` or a space; after `:`, `;` or `,` it is an item of a path list (`java -cp lib:http://etc/x`). The host must be
  `localhost`, an address or a dotted name. Residual: a path list that starts with such a URL
  (`-cp http://example.com/x`) leaves `/example.com/x` unread; no such top-level directory exists in the sandbox. Other schemes
  (`jdbc:postgresql://host/db`, `ftp://`, `file:///`) read as paths outside the worktree and deny. Failing closed is
  accepted.
- **Accepted false denies** from the above: a character no path rule reads splits a run, so `grep '^/api'` or a
  quoted `~/x` leaves an absolute fragment and denies `outside-worktree`.
- **Not closed by parsing**: code a runtime builds at run time (`node -e "'/et'+'c'"`) belongs with 5a's
  general-purpose-runtime item; the sandbox is the control.
- **Runner forms are forbidden by name** (owner 2026-12-22; widened by the 5b security and critic reviews): after
  any granted program that can run another named in its arguments, `sdlc` and `harness` deny. The runners are the
  JavaScript ones (`bunx`, `node`, `npm`, `npx`, `pnpm`, `yarn`), the JVM build tools (`gradle`, `gradlew`, `java`,
  `mvn`, `mvnw`: `mvn exec:exec -Dexec.executable=sdlc`), and `dart`, `docker`, `dotnet`, `flutter`, `swift`, `xcrun`
  and `xvfb-run`. A compiler test holds every granted command to the runners or to a named list of non-runners
  (scanners, `adb`, `drawio`, `git`, `gh`, `pod`, `maestro`, `xcodebuild`), so a new grant must be placed. The
  package names `sdlc-harness` and `harness-sdlc` (`@sdlc-harness/cli` normalises to them) and the binary name
  `git-push` deny wherever they appear. The normalised second request is lowercased, so case hides none of them, and
  a test holds every shell forbid lower case. `git-push` closes one name, not the operation (`pnpm exec git send-pack`
  is allowed): the read-only `.git` and a sandbox with no credentials are the controls, as for any program a build
  runs.
- **Accepted false denies** from the runner forbids and the lowercasing: `npm test -- harness`,
  `pnpm --filter harness test`, `npx vitest run test/harness/a.test.ts`, `pnpm test src/sdlc/x.test.ts`,
  `mvn test -pl harness`, `grep -r git-push src`, a path holding `/sdlc-harness/`, and any forbidden word in another
  case (`grep GH src` meets `forbid/shell/gh`). Each fails closed.
- **spec-integrity and checkout-scope** (5b): paths reach the resolver as written, so `..` applies after links. A
  commit names literal paths only and is judged by the files git would record. Residuals: a shell `cp`/`mv` target
  is not a known write (the read-only mounts are the control); a worktree git cannot read denies its commits.
- **A commit's text** (deny-secrets): each changed file's whole new text, read from the worktree, not its diff (§9.3
  says "staged diff"). Stricter: a secret already in a file stops a commit that touches it. No patch is parsed, so
  attributes and NUL bytes hide nothing; git runs with no system or global config, hooks off and a minimal
  environment. Each file is read whole up to the room left under 1 MiB for the commit; past that the commit denies,
  and the files after it are never opened. UTF-16 text (a NUL among the bytes) is read in both byte orders as well.
- **Which files are frozen** comes from a change-records reader the runtime injects (owner 2026-12-22, like the plan),
  never from the worktree, so a change cannot unfreeze its own files. With no reader, or with a records directory that
  is missing, every write and commit denies.
- **Not ported from spec-integrity** (outside the owner's ".harness/ plus frozen" scope, 2026-12-22): a record-like
  name outside `.harness/` (`verdict.json`, `gate-record.json`, `attestation.json`, m09d-records.test.ts:28): ours
  reads verdicts only from `.harness/`, through typed tools; the person's-own-session override (m04d.test.ts:78: no
  person runs a sandbox session); CI's identity (m04d.test.ts:468: the same calls as :92 and :116 deny here);
  `.claude/settings.json`; the case-fold half (a Linux sandbox); a frozen file edited from the main checkout or from
  outside the worktree (round4.test.ts:193: one worktree per run). An agent's own file under `.harness/re/`
  (m11c-review2.test.ts:47, its allow half) denies too: agents write the register through `rules_register`.
- **checkout-scope covers the shell** (SDD §9.3's table), which sdlc-harness's did not: each candidate is followed
  through its links.
- **deny-default-branch** judges the typed `commit` and `push`. Every shell form (refspecs, tags, `--all`, aliases,
  `sh -c`, merge, rebase, branch moves) already denies through 5a's `forbid/shell/git commit`/`git push` and
  default-deny. The rule reads three facts through `State`:
  - the checked-out branch (detached denies);
  - the protected and state branches, from `.harness/config.yaml` as committed on the plan's `baseBranch` (origin's
    ref when there is one) added to the defaults (main, develop, release/*, harness-state). The worktree's copy is
    never read, so a change cannot unprotect a branch (m16-hooks.test.ts:36). An empty or missing config gives the
    defaults; one that cannot be parsed denies;
  - the node, from a plan reader the runtime injects, because the plan lives on the coordination repository's change
    branch and M06's worker holds it (m20c-hooks.test.ts:185). With no reader, every commit and push denies.
  Only the running node's own agent, with a live lease, commits or pushes, and only on its node branch
  (`node.branch`, or `<plan.branch>--<node>`, as sdlc_state names it). This holds at any level, which is the owner's
  push answer: upstream let no agent push in a three-level change (m20c-hooks.test.ts:241). A typed push may name
  only that branch. The typed push's contract for M06 is `push{branch}`; a commit's is `commit{paths,message}`.
- **Agent names:** plan.json names a node's agent bare (`java-engineer`), while a run carries `plugin/agent`, so the
  rule accepts either. The compiler test holds bare names unique across plugins.
- **A re-freeze draft** counts as running (m20c-hooks.test.ts:731): `plan reopen --refreeze` leaves the spec node
  complete while its draft run holds a live claim on a `-s<n>` branch, and that node's agent may commit and push there,
  as upstream's `runningNode` reads it. The live lease is needed either way.
- **Recorded for M06** (owner 2026-12-22): the worker stamps the `Harness-Node` trailer and pushes an explicit
  `refs/heads/<node>` refspec from a scratch git environment (m20c-hooks.test.ts:327; m04d.test.ts:158, :442), so the
  rule has no trailer check. Node-branch sync (m20c-hooks.test.ts:248) and PR update-branch (:592) stay default-denied.
- **Not ported from deny-default-branch:** the worktree hand-out and lock rows (m20c-hooks.test.ts:418–543; the worker
  prepares and locks worktrees, SDD §6.1); the two-level and no-branching models (:194, :304, :362); a person's own
  session, CI identity and the Copilot payload (m04d.test.ts:182, :343, :382; guards.test.ts:58); the remote platform
  pointer's `platform.yaml` (m16-hooks.test.ts:314: here only the base branch's `.harness/config.yaml` is read, and
  one that cannot be parsed denies).
- **deny-direct-merge and deny-agent-approval** name the GitHub MCP merge, file- and branch-write, ruleset and review
  tools on any server (upstream's lists), so a later grant cannot open them. Their shell forms (`gh pr merge`,
  `gh pr review`, `gh api`) meet `forbid/shell/gh` first. Upstream judged `update_pull_request_branch` (D-48); here it
  is in no registry and stays denied (M06, above).
- **MCP registry status is honoured** (owner 2026-12-22): the compiler grants only an `approved` server's tools.
  Every server is `proposed` today, so every MCP call denies until an approver moves one (REQ-MCP-001's status; REQ-SEC-005). This closes the
  under-deny at c3b-run-grants.test.ts:190.
- **mcp-allowlist** reads the scope values a call names, per server's `scopeDimensions` (carried in the manifest), and
  keeps them within the run's squad's `mcpScope`. The squad file comes from a reader the runtime injects, from the
  coordination repository (SDD §6: "the coordination repository's squad file"), so a change cannot widen it
  (mcp-allowlist.test.ts:200). Upstream's keys are kept: issue keys give their project and an ARN anywhere gives its
  account, while free text (JQL, CQL) and ids that need a lookup are residuals. One change: upstream stopped reading
  past depth 8, and here that denies. A squad file that cannot be read denies scoped servers only. Its size and
  read time are the worker's (the reader is M06's); the decision keeps its 50 ms budget (c3b-run-grants.test.ts:432).
  - **Repositories are judged as owner/repo** (owner 2026-12-22): the squad names its repositories bare, so a
    platform reader the runtime injects qualifies each through `platform.yaml`'s repository URLs, and the rule compares
    the call's `owner` and `repo`. A missing, non-string or conflicting owner denies, and so does a repo with more
    than one `/`. A scope with no repositories never reads the platform. When the squad scopes repositories, a
    platform file that cannot be read, a repository it does not list, a URL that is not github.com's (GitHub
    Enterprise, `ssh://…:22/`), or one name listed with two repositories makes the scope unreadable, which denies
    every scoped server's calls, Atlassian and cloud ones included.
  - **A mapping under a scope key denies** (5b security review), so a scope value cannot hide one level down. A
    known false deny: Jira's `fields.project.key` names its project in a mapping.
- **Open (asked in the PR): MCP environment tiers.** 5a moved environments to this rule, but no fact names the tier a
  call reaches. A grant's `environments` never include `prod` (the access schema's enum), and an unknown tier has
  no check here.
- **Not ported from mcp-allowlist:** Claude and Copilot tool-name forms, the person's own session and the remote
  platform pointer (refs/harness/platform, HARNESS_SQUAD, platform.yaml; m16-hooks.test.ts:193–300,
  c3b-run-grants.test.ts:259–463). Here a run carries its squad and grants compile from this repository's
  governance/.
- **cost-guard** reads the spend tallies the runtime injects through `State.spend` (owner 2026-12-22): the run's own,
  kept by the plugin from each model call's usage (5c), and the plan's in M06. Nothing recorded denies nothing. At a
  tally's budget only reads and state tools pass: read, retrieve_context, search_memory, record_*, plan_* and
  evidence_attach. Any tally at its budget, the run's own included, lets the orchestrator finish (require-verdict,
  below, does not hold it). The shell passes only when every command is grep, find, ls or git status/diff/log/show with no
  redirect, whereas upstream denied even `git status` (m04f.test.ts:138). The deny tells the agent to record where it
  stopped.
- **Recorded for M06:** a plan `paused-budget` for its squad's budget denies with the run's own spend under budget
  (m04f-review.test.ts:56); this needs plan.json's spend and status, which the worker holds.
- **typed-arguments** (owner 2026-12-22; REQ-POL-003): Cedar reads no arguments (M01 S-07), so the compiler turns each
  `bashAllow` entry that narrows a typed tool's command into the arguments the tool may take, in the manifest. An
  entry it cannot translate fails the compile. The rule holds each agent to them:
  - evidence_attach's `kind`: the orchestrator test-report and scan-report, mcp-engineer test-report;
  - delivery_verify's `build_only`: the security-reviewer only `True`;
  - rules_register's `subcommand`: the orchestrator review and confirm, the rules-extractor candidates and validate.
    Only the orchestrator confirms.
  An agent records only the gates in its `gates.produces`, and only the orchestrator records a person's verdict
  (`human`), as upstream did (allowlist.test.ts:199–261). **Contract for M10 and M11:** `delivery_verify` takes
  `build_only: bool` and `rules_register` takes `subcommand: str`, the CLI's option names. evidence_attach and
  record_gate take sdlc_state's library names (`kind`, `gate`, `human`).
- **Not ported from the gate-record rows:** the flag orders, `--json` and the printf pipe forms, which became one typed
  call. The package-runner forms (`npx @sdlc-harness/cli gate record`) deny by name (above).
- **Stop rules** (owner 2026-12-22: in 5b, as engine checks; 5c wires the plugin's re-prompt).
  `PolicyEngine.after_turn(run, resumes)` answers Finish, or Resume(reason) while the hold has resumed the run fewer
  times than the bound (default 2, SDD §9.1), else Block(reason). A finish it cannot judge blocks, which replaces
  upstream's `stop_hook_active` (m04f-review.test.ts:151).
  - **require-verdict** holds the orchestrator while a plan node is `running`, `awaiting-gates` or `failed`, as upstream
    did. `awaiting-merge` passes (m20c-hooks.test.ts:657), and so does a plan at its budget or `paused-budget`.
  - **verdict-written** holds a reviewer in a change until a verdict of the change names its run. The runs come from a
    reader the runtime injects, `verdicts/history/` included (m04f-review.test.ts:126).
  Not ported: the Claude and Copilot Stop/SubagentStop event pairs and launch modes (m04f.test.ts:66, :123;
  m04f-review.test.ts:98), which have no counterpart in one Strands event.
- **Carried to 5c and M06** (the audit and agent-session hooks, which are no §9.3 rule):
  - run identity and attribution, which `init_agent` binds and the typed tools carry, never a payload, an env var or
    a shell line's `--node` or `--run-id`: conformance-build-record.test.ts:36, :50; m04e.test.ts:51;
    m05e.test.ts:51, :79, :133, :183; review-authors.test.ts:88, :106, :137, :184, :246; m22b-hooks.test.ts:233;
    mcp-allowlist.test.ts:122; m04e-review.test.ts:118, :141, :173, :251;
  - the per-run hash-chained audit segment, M06's writer (SDD §9.5): m04e.test.ts:139, :162, :202;
    m04e-review.test.ts:74, :99, :206, :231. The engine's record already keeps only `arguments_sha256`;
  - telemetry spans, one per decision, with no reason or input (5c plugin, M06 run fields): m07e.test.ts:61, :98,
    :122, :165, :279, :374;
  - the stop rules' timing in the plugin (5c): process.test.ts:63.
  - **Reversed on purpose:** upstream never denied when a record could not be written; here a sink that fails
    denies, because an unaudited allow is no allow (m04e.test.ts:219; m04e-review.test.ts:186; m07e.test.ts:452).
  - **For 5c:** `after_turn` writes no audit record yet (REQ-POL-007 covers stop decisions); the plugin's re-prompt
    writes it. `PolicyEngine(rules=())` runs no stateful rule, so 5c's wiring must pass `rules.RULES` and
    `rules.STOP_RULES`.
- **Parity** (`backend/sdlc_policy/tests/test_parity.py`): `data/parity/inventory.jsonl` gives each of upstream's 630
  hook cases its class: 106 ported as unit tests, 257 replayed, 42 carried (above), 138 with no counterpart and 87
  that map to a module's own tests, each with its note. The 257 replayed cases make 1427 calls, each recorded with
  upstream's answer and ours through `rules.RULES` and a clean state (the run on its running node's branch, nothing
  frozen or spent, every server `proposed`). Upstream's feature-branch records stand for our node branch; the three
  commit and push records made on `develop` or `release/2` carry that head. Ten properties name the test that covers
  them (`covered_by`).

  | upstream | ours | calls | what |
  | --- | --- | ---: | --- |
  | deny | deny | 1036 | |
  | allow | allow | 160 | |
  | allow | deny | 231 | stricter: default-deny 110 (forms in no grant), shell-unreadable 50, the typed tools' shell forms (`forbid/shell/gh` 32, `git push` 10, `git commit` 5, `sdlc …` 11), paths outside the worktree or in `.git` 11, MCP tools in no registry 2 (each counted by its first forbid) |

  No replayed call is looser than upstream, and the test holds it so: a write of `/workspace/.claude/settings.json`
  (m16-hooks.test.ts:356), upstream's deny and our allow, has no counterpart, since no Claude Code settings file
  configures a Strands run. It is no longer replayed (owner 2026-12-23, M05's exit). The inventory's `gap` marks and
  notes describe each case as it was classed early in 5b; later 5b commits (typed arguments, runner forbids, the
  symlink resolver) closed the under-denies some of them name. `calls.jsonl` holds the current answers, and the
  remaining marks are over-denies or timing notes. Each ported case names the test that covers it, and each carried
  case is cited here. Most calls are decided by Cedar and the splitter, not the stateful rules: default-deny 468,
  forbids 386, shell-unreadable 358, allowed by a grant 160, fail-closed 22, read-only-shell-write 21, typed-arguments 9,
  deny-default-branch 3.

## PR 5c
The Strands plugin in `sdlc_runtime` (REQ-RUN-001; `strands-agents==1.69.0`, M01's pin; `strands-harness` waits for
M06's agent builder) and step 4 in the engine. Owner 2026-12-22 and 2026-12-23: step 4 is for MCP calls only; on
resume steps 1 to 3 decide again and the approval echoes the call's digest in every profile; the requester check is
now; the spend hook is now and pricing is M06's (D-33).

- **Step 4 in the engine** (SDD §9.4, REQ-POL-005, -010). `decide` answers `AskPerson` when steps 1 to 3 allow an
  MCP call to a `write` tool, in every profile, and writes no record for it. `settle` records step 4's outcome
  once: the ask (lite, regulated), the classifier's verdict (smart only: D-24), or the person's answer. So a call
  re-decided on resume is not recorded twice. An unknown profile denies every call; so does an ask over its budget.
  - **Grant `ask` reads wait for #38** (D-59, F-005): until it is approved, only granted writes reach step 4.
    `compile.py` already runs `validate_mcp_access`, so an `ask` naming a tool its grant does not give will fail the
    compile here once the field lands.
- **The person's answer** (`{decision, digest, approver, reason}`, the console's contract for M08). It must echo
  `call_digest(call, run_id, ask_id)`: the full SHA-256 of the call, the run and the ask (the tool use the interrupt
  holds), so it cannot be replayed onto another call, run or ask (security review of 91d1a02). In regulated the
  approver and the run's `requester` must both be GitHub logins (`@` optional, any case) and not the same one
  (REQ-APR-004); an email, team or `jira:` entry cannot be told apart, so it denies. `Run.requester` is bound by the
  worker (M06), and M07 makes the identity real.
- **Records** (REQ-POL-007). The decision record gains `ask`, `result`, `finish`, `resume` and `block`, the steps
  `person`, `classifier`, `result` and `stop-rules`, and three fields: `model` (the classifier's alias), `reason`
  (the classifier's or the person's own reason, screened by `secret_shapes` and capped at 200 characters; an error is
  kept by its type only) and `result_sha256`. M06's chain writer must carry them. `after_turn` now records each
  answer (the 5b note), and an unaudited finish blocks; `after_call` records a result by its hash, and an unaudited
  result never reaches the model. `refuse` records the plugin's own fail-closed denies. `end_run` drops the run's
  cached principal (the 5a note).
- **The plugin** (`PolicyPlugin`; SDD §9.1). The run is the instance's, never the event's agent (delegates share the
  plugin, M01 S-02), and only the first agent it is attached to finishes the run. Which calls were asked lives in
  `agent.state`, which the session keeps: a pending ask survives a worker restart (M01 S-03), and the classifier is
  not asked again on resume. A turn's tool calls run concurrently, so the mark is merged into state read after the
  classifier's await (security review of ce1d16e). `tool_names` maps a Strands tool name to the engine's
  (`mcp:<server>:<tool>`); M06's builder supplies it, and a name it does not hold is denied by Cedar's schema.
  `policy_engine(bundle, sink, state)` passes `rules.RULES` and `rules.STOP_RULES` (the 5b note).
- **The classifier** sits behind a Strands-free interface (`Classifier.classify(ClassifierRequest) -> Verdict`): it
  sees the structured call, the rule, agent and profile, never the conversation, and the same call as JSON inside
  the untrusted-data envelope, the form the model is given (SDD §9.4). The "resolved model" §9.4 names is the
  alias here; resolving it through the router is M06's and M12's. An error, a timeout (10 s default),
  a missing classifier or anything that is not a verdict denies. The real one through the gateway is M12's.
- **The envelope** (SDD §9.6, REQ-POL-009), ported from `spikes/m01/envelope.py`: every result's blocks sit between
  an opening and a closing text block naming the source (the tool, its path, or the URL without its query). JSON,
  image and document blocks stay inside. The nonce is per envelope, which is stronger than §9.6's "random per run".
  No tool is exempt, a denied call's message included.
- **Spend**: each model call's usage (`stop_response.message["metadata"]["usage"]`) and the run's alias go to an
  injected tally. Turning tokens into the USD that `cost-guard` reads is M06's (D-33).
- **Carried cases now covered** (`backend/sdlc_runtime/tests/test_plugin.py`):
  - one span per decision, with its run, agent, event, tool and decision and no reason or input, a denial no error:
    `test_each_decision_is_one_span_with_no_reason_or_input` (m07e.test.ts:61, :98);
  - the stop rules' timing on their real path: `test_the_runtimes_engine_runs_the_ported_rules_and_stop_rules`
    (process.test.ts:63).
  The run's identity comes from the plugin instance, never an event's payload (`test_a_delegates_turn_end_is_not_the_runs`).
- **What ends a turn** (critic on 5c; security review of e27202d). The stop rules judge every end but the known
  non-finishes: a pause for a person or a checkpoint, a worker's cancel, a `limit_*` reason and a model failure
  record nothing and do not end the run (the worker does, M06). Anything else is judged, a structured-output finish
  (`tool_use`) and any reason a later Strands adds included; the list is pinned to 1.69.0's `StopReason`. A tool input that is not a mapping is refused and recorded. The person, stale
  and requester records name the approver by login, or `unnamed`; a secret-shaped approver is never recorded. A
  call changed while it waited (the pending tool use Strands resumes from) denies as a stale approval.
- **Characterisation, not red first**: `test_a_result_that_cannot_be_audited_never_reaches_the_model` and
  `test_every_tool_the_agent_holds_passes_the_plugin` pinned behaviour the plugin already had; `policy_engine` came
  in a `fix` commit with its test.
  The rest of the carried rows stay M06's: the per-run hash-chained segment, run start and stop records, the
  change found by branch, and the remaining span fields (m07e.test.ts:122, :165, :279, :374).
- **Left for M06**: the agent builder that attaches the plugin to every agent, passes the root agent explicitly
  (here: the first one attached) and supplies `tool_names`, the
  memory store that asks `decide_memory_write`, the tally's pricing, `strands-harness`, and REQ-POL-001's
  enumeration over a built agent's real tools (here: the tools of a test agent).

## M05 exit (one PR, owner 2026-12-23)
All of M05 lands as one PR: 5a, 5b and 5c (#36, #37, #39, to be closed in its favour) with their commits,
`feature/spec-mcp-ask` merged in for D-59 (#38, with #22 under it, so this PR merges after both), and the last
criterion:

- **Grant `ask` reads** (D-59, F-005; SDD §9.4, carried SH-13 §3). The compiler names each agent's asked tools in the
  manifest (`ask`), from every grant that gives the agent a tool and lists it in `ask` or covers it with `all`. Only
  an approved server's tools count, and an agent with none has no key, so the golden bundles are unchanged (no grant
  in `governance/mcp-access.yaml` asks yet). Step 4 asks an MCP call to a write tool (`ask/write`) or to a tool in the
  agent's `ask` (`ask/grant`), in every profile; built-in and typed tools never reach it. An `ask` naming a tool its
  grant does not give fails the compile (#38's `validate_mcp_access`).
- **The parity gap** is closed as above.

| Exit criterion (build plan, M05) | Tests |
| --- | --- |
| Parity: every ported hook case passes as a tool-call case | `test_parity.py`: 1427 calls with upstream's answer, none looser; every one of the 630 cases has its disposition |
| Fault injection denies | `test_engine.py`: no bundle, a bundle that does not parse, an unfilled context key, over budget, a rule, sink or forbid that errors, a rule reading state it was not given; `test_plugin.py`: a plugin error, an unaudited result, an input that is no mapping |
| In smart a Cedar or stateful-rule deny is never overridden; a classifier error or timeout denies | `test_plugin.py`: `test_in_smart_*` (a deny never reaches the classifier; error, timeout, a missing classifier or a non-verdict denies) |
| Every result reaches the model inside the untrusted-data envelope | `test_envelope.py`; `test_plugin.py`: every result, a denied call's message, a source that cannot be read, the classifier's input |
| A web call or memory write holding a planted secret is denied | `test_rules.py`: a URL carrying a secret, a memory write judged by deny-secrets; `test_secret_shapes.py` |
| D-59: a write and an asked read pause in lite; an unasked read and a built-in or typed call do not; one asking grant is enough | `test_engine.py`: the D-59 section (both grant orders; step 4's own MCP-only guard); `test_plugin.py`: `test_a_granted_mcp_write_pauses_for_a_person_in_lite_and_regulated`, `test_a_read_its_grant_asks_about_pauses_in_lite`; `test_compile.py`: the manifest and the refused `ask` |

