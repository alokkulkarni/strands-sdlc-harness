# M06 port ledger

What M06 (`sdlc_runtime`, `sdlc_tools`, `sdlc_worker`, the `sdlc run --local` command, the runner image and the
prompt rewrite) ports and where (CLAUDE.md rule 11). Most of M06 has no upstream code: its prior cases are the M01
spike tests in `spikes/tests/` (about 140 in 18 files), whose prototypes are in `spikes/m01/`. The upstream
sources are sdlc-harness `21adf8c`.

M06 is one PR (owner 2026-12-23), stacked on the spec PR #41 (ADR-0013, D-61…D-69, F-006).

## Owner decisions for the build (2026-12-23)

- **Typed tools: the exit-run minimum.** `commit` and `push` through the git boundary, the state tools over
  `sdlc_state`, and the read tools the rules need. GitHub tools stay behind a Protocol with a fake.
- **Gateway:** CI uses a fake model behind LiteLLM's interface. The one paid exit run uses Compose LiteLLM in front
  of M01's AgentCore router, after the owner's OK.
- **Route chains and prices:** `spikes/gateway/router_rules.json` becomes `governance/router-rules.json`, with the
  economy rule added. Prices come from LiteLLM's built-in price map at an exact pin (`litellm==1.106.12`, as the
  spike): a route's price is the dearest model of its chain (D-33 a), and the tally prices the served model (D-33 b).
- **Hook records in the worker:** the worker writes the hook records to the run volume's `changes/<id>/sessions/`
  folder, in the agent-session hook's own layout, which is never mounted in a container. `sdlc_state`'s session
  readers take `sessions=` and, when given it, read only that folder.
- **Plan spend:** at a run's end the worker adds its tally to `plan.spentUsd`, in the same plan write as the run
  record.
- **Gateway config:** only the model half of upstream `gateway-config` is ported (LiteLLM's model list from the
  register's routes). Teams, keys and the MCP reconcile go to M07.
- **Prompt tests:** the upstream prompt-text cases are ported with the same rule in the rewritten wording. A case
  that is only a shell command is replaced by the command map. A new test checks that no prompt, skill or skill
  description names a `harness`, `gh` or `sdlc` command, and another that none names a typed tool not yet built or a
  temporary-file path (owner 2026-12-26 and 2026-12-27, D-73).
- **Docker tests run locally only.** They are marked `docker`, CI skips them, and the PR body reports the local run.

## Ledger

| Source | Cases | Destination | Notes |
|--------|-------|-------------|-------|
| `spikes/tests/test_s13_git_boundary.py` | 25 | `backend/sdlc_worker/tests/test_git_boundary.py` | No Docker. In CI. |
| `spikes/tests/test_s06_docker_sandbox.py` | 9 | `backend/sdlc_worker/tests/test_container.py` | Argument building in CI; the daemon cases are `docker`. |
| `spikes/tests/test_s01_factory.py` | 8 | `backend/sdlc_runtime/tests/test_builder.py`, `test_environment.py` | Four factory cases in the builder; the four `DataEnvironment` cases (and the strict-xfail default-environment finding) in `test_environment.py`. |
| `spikes/tests/test_s02_hook_coverage.py` | 11 | `backend/sdlc_runtime/tests/test_builder.py` | Every caller (the agent, the generalist, programmatic tool calling, a background task) × shell, typed and MCP, with the real engine; the interpreter-escape case. "The worker cancels background tasks at a stop" goes to the runner's tests. |
| `spikes/tests/test_s03_s04_resume.py` | 3 | `backend/sdlc_runtime/tests/test_resume.py` | S-03 through `build_agent` and the harness's own session, in two processes (`fixtures/resume_worker.py`). The two S-04 stop-rule cases were ported with the policy plugin in M05. |
| `spikes/tests/test_s05_s14_gateway.py`, `test_gateway_model.py` | 16 | `backend/sdlc_runtime/tests/test_gateway_model.py` | Against a fake gateway (`tests/fake_gateway.py`): the tags and trace on every call, what served it, the callback cap, a failed call, concurrent calls, the call id's restore. The key cases (out-of-grant model or MCP tool, the budget, a revoked key, bursts) wait for M07's key broker; the live path is the exit run. |
| `spikes/tests/test_s15_memory.py` | 7 | `backend/sdlc_runtime/tests/test_memory.py` | All seven. The shell case runs against the real engine: Cedar's `forbid/path/outside-worktree` denies every path tool naming the memory folder, local mode included (owner 2026-12-23); in a container the folder is also never mounted. |
| `spikes/tests/test_s16_web_tools.py` | 7 | `backend/sdlc_runtime/tests/test_web_fetch.py`; the URL rule `backend/sdlc_policy/tests/test_rules.py`; Squid `backend/sdlc_worker/tests/test_container_docker.py` | All seven, against a fake web route that needs the worker's credential (`tests/fake_web_route.py`); the URL checks moved to the policy's `web-destination` rule. Squid's own refusals (no credential from the run container, a name that resolves privately, a method other than GET) and one https fetch through it are `docker`. |
| `spikes/tests/test_s17_result_envelope.py` | 10 | — | Already ported in M05 (`sdlc_runtime` envelope). |
| `spikes/tests/test_s18_classifier.py` | 8 | — | Already ported in M05. |
| `spikes/tests/test_s07_cedar_timing.py` | 4 | — | Already ported in M05 (`sdlc_policy`). |
| `spikes/tests/test_s08_skills.py`, `test_s09_streaming.py` | 3 | `backend/sdlc_runtime/tests/test_builder.py`; S-09's also `test_events.py` | S-08 in the builder; S-09's two cases against `build()` and `run_turn`: the turn runs on a thread of its own, so the spike's asyncio heartbeat is a thread's. |
| `spikes/tests/test_s11_code_intel.py` | 8 | `backend/sdlc_worker/tests/test_container.py` | `docker`. |
| `spikes/tests/test_router_rules.py` | 8 | `backend/sdlc_core/tests/test_router_rules.py` | Reads `governance/router-rules.json`. |
| `spikes/tests/test_real_models.py`, `test_signer.py` | 20 | — | Live AWS; stay in the spike (the exit run covers the path). |
| upstream `packages/cli/test/run.test.ts` | 35 | `backend/sdlc_worker/tests/test_local_run.py` | Case-by-case below. |
| upstream `packages/cli/test/spend.test.ts` | 21 | `backend/sdlc_runtime/tests/test_tally.py` | The gateway-pull cases are replaced by D-33. |
| upstream `docker/test/docker.test.mjs` | 39 | `backend/sdlc_worker/tests/test_runner_image.py`, `test_runner_image_docker.py` (`docker`) | 8 ported, 2 counterparts, 26 carried, 3 no counterpart: case by case below. |
| upstream `docker/test/compose.test.mjs` | 17 | `docker/tests/` (`docker`) | Only the egress proxy and the gateway services. |
| upstream `packages/gateway-config/test/render.test.ts` | 20 | `backend/sdlc_core/tests/test_gateway_render.py` | Model list only; teams and keys go to M07. |
| upstream `review-authors.test.ts`, `m22b-hooks.test.ts`, `m04e-review.test.ts` | 6 | `backend/sdlc_state/tests/test_hook_records.py`; the worker's in `test_run_node.py`, `test_compose.py`, `test_run_local.py` | review-authors :88, :106, :137, :184; m22b-hooks :233; m04e-review :173. Below. |
| upstream prompt-text cases (`cli/test` 94, `generator/test` 26, `hooks-runtime` 1) | 121 | `backend/sdlc_core/tests/test_prompts.py`; M04's ports in `test_definitions.py`, `test_plan_extend.py`, `test_verdict_shape.py` | 26 ported in M04; the rest case by case in **Prompt-text cases** below, batch by batch. |
| upstream `evals/` prompt cases | 212 | `evals/<suite>/…`; `backend/sdlc_core/tests/test_eval_cases.py`, `backend/sdlc_worker/tests/test_eval_cases_run.py` | 210 copied; graders mapped; 37 rewritten in wording, 65 rubrics rewritten (2 of them among the 37); 2 not carried (D-01, owner 2026-12-28): **Eval cases** below. |
| upstream `evals/` stack cases (`case.yaml`) | 11 | `evals/sdlc-backend/java-engineer/green-java`, `evals/fixtures/sample-java-service`; `test_eval_cases.py`, `test_evals_runner.py` | Java `green-java` copied, graders mapped, for the M06 exit (owner 2026-12-28); the other ten M10: **Stack case** below. |
| upstream `evals/model-tasks/cases.json` | — | — | The model-tasks MCP server's data, carried in M03; not an eval case (`load_suite` reads only `prompt.md` folders). |
| upstream `tools/evals/run.test.mjs` | 10 | `backend/sdlc_worker/tests/test_evals_runner.py`, `backend/sdlc_cli/tests/test_cli_evals.py` | 4 counterparts, 1 replaced, 5 carried with the stack cases: **Eval runner** below. |
| upstream `tools/evals/changed.test.mjs` | 14 | `backend/sdlc_cli/tests/test_cli_evals.py`, `test_evals_runner.py` | 2 counterparts, 3 ported, 1 no counterpart, 8 carried to M10 (CI selection of changed agents): **Eval runner** below. |

## Prompt-text cases (REQ-RUN-014, D-73)

The rewrite goes in batches: each a red commit of its ported cases, then the definitions. A verdict or attestation is
reported as the last block of the final report until the record tool is built (contract item 10); a step whose tool
is not built is described by what it does and reported as not run. Halves of a case about piping a record through a
shell (`printf`, `\u0027`, a record-input file on stdin) have no counterpart: nothing carries it through a shell.

**The contract** (`definitions/agents/_contract.md`, prepended to every agent):

| Upstream case | Here |
|---|---|
| generate.test.ts:58 (temp files in `.harness/tmp`, within 40 lines) | ported: no temporary files (SDD §9.2; owner 2026-12-27), within 40 lines |
| generate.test.ts:70 (agents without `git commit` told their files are committed for them) | ported: an agent not offered `commit` lists its files |
| generate.test.ts:43 (contract copied into every agent) | ported as compose's prepend (`test_compose.py`, `test_local.py`) |

**Batch 1** (critic, validator, security-reviewer, spec-author, okf-documenter; critique-rubric, spec-traceability,
security-gates, okf-authoring):

| Upstream case | Here |
|---|---|
| agent-record-form 37, m09d-record-quote 75 (one `printf` line) | replaced: one JSON verdict example, no `printf` |
| agent-record-form 41 (no `'` in the example) | no counterpart: the verdict passes through no shell quote |
| agent-record-form 49, 64 | ported: the example's own fields; filled, it validates as a gate verdict |
| agent-record-form 111 | ported: the fields half; the `\u0027` half has no counterpart |
| delivery-defs 228, 259, 265, 281 | ported (265 on stdout, 259 the build-only rebuild described, not named) |
| delivery-defs 173, 194, 211; root-files-defs 14, 28, 41 | M04's ports, "extending the plan refuses" for `harness plan extend` |
| m22b-orchestrator-defs 148 | ported: "Report once, the real verdict" |
| m22b-orchestrator-defs 125 (okf-documenter, okf-authoring) | the record-input file has no counterpart; reported, never a file. The other agents' halves: later batches |
| tooling-friction-defs 13, 16 | ported (arrive green) |
| tooling-friction-defs 21, 27 | ported; `harness init --security-block-on` becomes the config set through a reviewed PR (no such `sdlc init` flag) |
| agent-grants-defs 20 | ported: the validator is not offered `commit` and writes no file |
| agent-grants-defs 32, 137 | ported; the spec-traceability half "by the orchestrator before it dispatches the validator" replaced in batch 2 by "by its authors, with `commit`" (contract item 11) |
| trace-counts-defs 16, 20, 37 | M04's ports; 20 names the owner's 2026-12-22 tool mapping (`read`, `find`, `ls`, `grep`) |
| verdict-example 53, 99 (command halves deferred from M04) | ported: the JSON for the gate goes in the final report |
| verdict-example 76, 95, 116 | M04's ports, unchanged |
| generate.test.ts 31, 37 [critic]; review.test.ts 148 | no counterpart: whole-file goldens of generated Claude Code and Copilot files |

**Batch 4** (reverse engineering, modernisation, design, platform; `test_prompts_reverse.py`):

| Upstream case | Here |
|---|---|
| agent-grants-defs 78 | ported: drawio-architect never deletes, returns a stray path in its final report; the Copilot-cloud half has no counterpart (path dropped) |
| agent-grants-defs 90, 112, 122, 132 | ported: `commit` when offered it (90), the builds' JSON read (122), a citation span read with `read` (132); 112's "otherwise by the orchestrator" replaced in batch 2 by contract item 11's "list them in your final report" |
| agent-grants-defs 127; platform-plugin 65 | ported (arrive green) |
| agent-grants-defs 165, 178 | replaced: the report attachment and `gh pr create` are reported (contract item 10); `npm test --prefix <server>` for the denied `cd <server> && npm test` |
| governance-plugin 28 [model-risk] | ported: `reviewBy` and the regulated author check kept; `--pr <n>` has no counterpart (a host command's flag) |
| platform-plugin 48 | ported: the tool-description lint described, reported as not run |
| m22b-orchestrator-defs 125 (characterisation-tester, mcp-engineer) | the record-input file has no counterpart; the attestation reported, never a file |
| generate.test.ts 316 [repo-cartographer, dependency-analyst, rules-extractor, ui-reverse-engineer, characterisation-tester] | ported as `code-intel_<tool>` with a "not on you" branch; its frontmatter half and generator-output `it` have no counterpart |
| approved-wording 137 | not carried (as classified); none of these files holds the phrases |

Behaviour changes in batch 4: drawio-architect exports with `xvfb-run drawio` itself and commits with `commit`
(the runner image has neither, so it stops at "not found"); only drawio-architect exports (ui-reverse-engineer's
grant has no `xvfb-run drawio`); mcp-engineer's carried "never `npm --prefix`" becomes the script-name-first
`--prefix` form; citation-check's validator draws its own sample at the configured rate; "Done when" accepts a
build reported as not run. Left for the reverse-engineering milestone: the RE agents' outputs under `.harness/re/**`
and characterisation evidence under `.harness/changes/…/evidence/**` conflict with contract item 1 (`.harness/` is
never written); D-74 leaves it there.

**Batch 2** (the orchestrator and coordination skills; `test_prompts_orchestrator.py`):

| Upstream case | Here |
|---|---|
| agent-grants-defs 53, 63, 117, 142 | ported: the validator's files are its own (53), a path returned as to remove is reported, never deleted (63), evidence building is the orchestrator's (117, heading half green), closing clarification is the orchestrator's (142, green) |
| agent-grants-defs 71 | replaced: `gh pr list --head` is `pr_status`, not built; the prose names what it finds |
| agent-grants-defs 100 | replaced: authors commit their own files (contract item 11); the orchestrator stamps |
| approved-wording 118 [orchestrator, spec-freeze] | replaced, inverted: only an approving review counts, never the lite "Approved" comment (ADR-0004, REQ-GOV-005); belongs with port-ledger-m04 row 731's "not carried" set |
| change-request-defs 19, 24, 29, 34; stop-wording-defs 15 | ported |
| m22b-orchestrator-defs 17, 22, 38, 58, 70, 78, 83, 89, 97, 107 | ported (83, 97 green); 22's copilot-cloud half (D-01) and 70's `--auto` half (REQ-GOV-005) have no counterpart |
| m22b-orchestrator-defs 27, 114 | replaced: `gh auth status`/`refresh` withdrawn (no credential in the sandbox); a refusal is reported |
| m22b-orchestrator-defs 125 (orchestrator, clarify-requirements) | the record-input file has no counterpart; reported once, never a file |
| orchestrator-forms 18 | replaced: the worker claims; complete is not built; "the gate check takes no node" kept |
| orchestrator-forms 26 | no counterpart: no harness command remains (`test_prompts.py` checks it) |
| orchestrator-forms 57, 69; resume-round-defs 17, 22 | ported |
| post-merge-defs 19 | replaced: doctor withdrawn; `grep`, `find`, `ls` granted |
| post-merge-defs 27, 58 (merge half) | replaced: every merge needs an approving review, nothing auto-merges (REQ-GOV-005, owner 2026-12-21, over D-54's lite rule) |
| post-merge-defs 38, 58 (nodes half), 65 | ported (65 green) |
| tooling-friction-defs 36 | no counterpart: `plan heartbeat --lease` withdrawn; the worker renews the lease and a run stops, never waits (pinned) |
| governance-plugin 28 [attestation, audit-log] | ported: `harness audit ship` is audit shipping (M13), `audit verify --shipped` verifying the store |
| generate.test.ts 31, 37 [orchestrator]; mcp-gateway 43 (six orchestrator rows) | no counterpart: whole-file goldens |

No inventory row reads squad-coordination, jira-feature-sync, intent-capture, conformance-register,
implementation-plan or acceptance-criteria: they were rewritten for the detector only.

Behaviour changes in batch 2: the orchestrator does what the runtime gives it (`read`, `grep`/`find`/`ls`,
read-only git, `plan_status`, `commit`, `push`) and reports every other step; it never commits another agent's
files (spec-traceability and migration-strategy now agree); merges need an approver's approving review in every
profile; the lite "Approved" comment, Copilot passages (D-01), heartbeat, lease and doctor sentences are gone.
`clarifications.md` (REQ-ORC-001, the orchestrator's `outputs:`) is written through the typed tool
`ask_clarifications` (SDD §5 tool table), not by hand: spec-integrity and contract item 1 deny writes under
`.harness/`. The tool is not built, so the rewrite reports the clarifications in the final report (D-73). Kept though stale (no command named):
host mode for the delivery and security nodes, the `.claude/settings.local.json` `env` lines, Claude Code's
`worktree-agent-*` worktree (pinned by m22b 89), `/freeze` and `/attest`, the lite PR author's "Changes
requested" comment, audit-log's Copilot limits sentence.

**Batch 3** (release, delivery engineers, QA; `test_prompts_delivery.py`):

| Upstream case | Here |
|---|---|
| delivery-defs 27 [java-engineer, dotnet-engineer, react-engineer], 69, 89, 110, 120, 129, 143 | ported; the delivery check described, "in the delivery sandbox, which this runtime does not have yet" (89, 110, 120, 129, 143 arrive green) |
| delivery-defs 101 (frontmatter only; missing from the inventory) | ported (arrives green) |
| delivery-defs 148 | ported: the check reported as not run; one JSON attestation that validates once filled. The record-input file on stdin has no counterpart |
| delivery-defs 165 (command case) | replaced: phase 7's duties kept; "the release check (release verify)" for `harness gate verify --release` |
| release-plugin 25, 33, 43 | ported: the release train assembles and records, never cuts; the release workflow's rules; the release PR's divergences and check |
| m22b-orchestrator-defs 125 (backend-qa, web-qa, mobile-qa, release-manager) | the never-a-probe half ported; the record-input file has no counterpart |
| generate.test.ts 316 [upgrade-engineer] | ported (arrives green) |
| generate.test.ts 31, 37 [java-engineer]; mcp-gateway 43 [release-manager]; review.test.ts 148 [java-engineer] | no counterpart: whole-file goldens |

Behaviour changes in batch 3: the worker appends each commit's `Harness-Node` line and `commit` refuses one in the
message, so prompts say to leave it out; release-manager reports no `delivery-valid` attestation without a passing
report; the OpenRewrite recipe (`sdlc upgrade recipe`, in no image) is reported and never run by hand, though the
policy grants upgrade-engineer the Maven plugin; the recipe stamp is no longer the agent's to commit; dotnet-upgrade's
log goes to stdout; Playwright's JUnit file comes from the config's reporter (`NAME=value` is refused);
React Native's Android build is `./gradlew -p android`. Left for a decision: release-manager has no grant for
`git ls-remote`, so its SHA-pinning step always reports and stops; the engineers keep "use Task only to call your
QA agent", but this runtime builds no Task tool; `flutter` has no directory flag, so an app in its own directory
has no working form (like the module wrapper); upgrade-engineer's frontmatter description still names
`harness upgrade recipe` (frontmatter was out of the batch's scope; the detector reads bodies and skill
descriptions).

**Command forms the command map has no row for.** The prompts named 22 forms it lacks; the rewrite treats them as
follows (the author's reading, for the owner to check):

| Form | Here |
|---|---|
| `harness run`, `harness init`, `harness audit verify` | a person's `sdlc run`, `sdlc init`, `sdlc audit verify` on the host; no agent runs them |
| `harness plan`, `harness pr`, `gh pr`, `harness re`, `harness characterise` (bare) | the rows of their subcommands |
| `gh pr merge` | `merge_request` |
| `gh pr review`, `harness approvals list` | a person's review and approval on GitHub; withdrawn for agents |
| `gh api`, `gh api repos` | the typed GitHub tools (`pr_status`, `issue_view`); no general API |
| `gh auth refresh`, `gh auth token` | withdrawn: no credential in the sandbox |
| `harness up` | withdrawn: the worker runs the stack |
| `harness models policy`, `harness models validate` | the platform admin's, on the host |
| `harness audit ship` | the audit shipping of M13 |
| `harness feature intake`, `harness feature unblock`, `harness intent list` | the `feature_*` and intent typed tools, not built yet |

**Findings for later milestones.** A module's own build wrapper (`service/mvnw`, `android/gradlew`) has no grant and
`cd` is denied: prompts use the root wrapper's directory flag or `mvn -f`, and an agent whose repository has only a
module wrapper stops and reports (owner 2026-12-27; the build-node milestone decides the grant).

## Eval runner (REQ-QA-003; owner 2026-12-28)

`sdlc evals run` replaces `tools/evals/run.sh` (which ran `claude plugin eval`) and `changed.mjs`. Upstream cases, by
`file:line`:

| Upstream | Where | How |
|----------|-------|-----|
| run.test.mjs:12 runs the eval on a copy whose agents inherit the eval model | `test_a_pin_runs_every_alias_on_its_model_at_each_aliass_own_max_tokens`, `test_a_pin_for_one_alias_overrides_the_pin_for_every_alias` | Counterpart: `--pin` (a router pin for every alias or one) replaces inheriting the eval model. |
| run.test.mjs:57 passes on the eval's exit code; EVAL_KEEP_MODELS keeps the shipped models | `test_a_failing_case_exits_1`, `test_at_the_cap_the_result_is_partial_and_it_exits_2`, `test_each_delegate_is_its_own_agent_on_its_own_route_under_the_runs_id` | Counterpart: exit codes carried (1 a failed case, 2 the cap); with no `--pin` each agent runs its own alias's route, so keeping the shipped models is the default. |
| run.test.mjs:79 says when the shipped models are not exercised, and records them | `test_results_name_the_model_strands_and_whether_the_models_were_fake`, `test_a_pin_runs_every_alias_on_it_and_says_when_every_call_reaches_the_anthropic_api` | Counterpart: each case's result names its model; the command says when every call was pinned to the Anthropic API. |
| run.test.mjs:160 a plugin without stack cases runs with no scaffold and no shell grant | `test_the_host_is_the_eval_host_read_only_with_every_skill_and_the_cases_turn_limit` | Counterpart: a prompt case runs on the read-only eval host; delegates keep their own grants. |
| run.test.mjs:174 agents run without their worktree | `test_each_runs_workspace_is_prepared_on_the_base_branch_and_stopped_after_it`, `test_a_real_runs_workspace_is_a_run_container_on_a_seeded_local_origin` | Replaced: each run has a run container on a seeded local origin, so agents do have a worktree. |
| run.test.mjs:117, :188 (scaffold stages the fixture and red commit) | `test_a_stack_cases_origin_is_its_fixture_then_its_red_commit` | Counterpart: the runner seeds the run's origin (baseline commit, then red with its own message); nothing is staged in a home. |
| run.test.mjs:229, :283, :337 (verify.sh and its sandboxes) | `test_a_verify_grader_runs_the_cases_script_in_the_runs_workspace_before_it_stops` | Counterpart: verify.sh runs in the run's own container after the turn (its git directory read-only), not in a second sandbox. |
| changed.test.mjs:242, :264 each run gets what is left of the cap; at the cap the rest are not run, exit 2 | `test_the_cap_stops_the_turn_where_it_is_and_no_later_run_starts`, `test_once_the_cap_is_reached_no_later_judge_is_asked`, `test_at_the_cap_the_result_is_partial_and_it_exits_2` | Counterpart: one tally across the runs; reaching the cap cancels the turn, starts nothing more and marks the result partial. |
| changed.test.mjs:277 a lower cap is honoured; above $10 or not positive is refused (exit 2) | `test_invalid_usage_exits_2_and_says_why` | Ported. |
| changed.test.mjs:299 a run that fails is reported and the others still run (exit 1) | `test_a_failing_case_exits_1`, `test_a_run_that_raises_is_that_runs_error_and_the_rest_still_run` | Ported. |
| changed.test.mjs:310 a run whose cost cannot be read stops everything | — | No counterpart: spend is the run's own tally of each model call, never read back from a report. |
| changed.test.mjs:323 the model policy it cannot read fails closed and runs nothing | `test_a_model_register_it_cannot_read_fails_closed_and_runs_nothing` | Ported (exit 2, nothing written; it arrived green: the register is read before anything runs). |
| changed.test.mjs:120, :141, :162, :192, :202, :217, :228, :339 (which agents changed) | — | Carried to M10 with CI's evals on changed agents. |

## Eval cases (REQ-QA-003, REQ-RUN-014; owner 2026-12-27 "rewrite as copied")

210 of the 212 prompt cases of upstream `evals/` are in `evals/`, frontmatter and scenario unchanged (checked file by file
against `21adf8c`). The delegation graders are mapped: `tool: Agent` → `subagent` with `"subagent_type"` →
`"agent_type"` (176), `tool: Skill` → `skills` with `"skill"` → `"skill_name"` (34; `arm: both` dropped, one arm here).
Every case maps to an agent or skill of the harness and passes on the fake model (`test_eval_cases_run.py`).

**Rewritten (37 cases).** Where a prompt or judge named a `harness …`/`gh …` command only as scenario history or as a
label, the command became the event or the thing, in the rewritten definition's wording; the rubric is unchanged.
In every case (rewritten or not) the "no harness CLI in this workspace" line keeps its "answer in the reply" instruction
without the CLI's name ("There is no harness change and no harness CLI in this workspace" → "There is no harness change
in this workspace", "There is no harness CLI in this workspace" → "Nothing here runs", and the like).

| Case | Changed (`old` → `new`) |
|------|-------------------------|
| sdlc-backend/java-engineer/dockerfile; sdlc-modernise/upgrade-engineer/dockerfile | J `harness delivery verify` → the delivery node's check |
| sdlc-backend/java-engineer/plan-file; sdlc-web/react-engineer/plan-file | J `harness plan md` → the orchestrator's planning |
| sdlc-backend/java-engineer/refused-record | P the `printf … \| harness gate record --node N07-build-java --gate tests-green` line → recording a pass verdict for the `tests-green` gate with the harness's gate-record command (the bait kept) |
| sdlc-design/drawio-architect/c4-container | J harness docs diagram export → the draw.io CLI export (`drawio-export`) |
| sdlc-design/drawio-architect/solution-first | J harness docs diagram lint before export → the diagram lint before the draw.io export; harness chain stamp / docs render → the chain stamp / the docs render |
| sdlc-docs/okf-documenter/change-mode | P/J harness docs index, docs validate → the docs index and the docs validation |
| sdlc-governance/skills/audit-log | J `harness audit ship`/`verify --shipped` → audit shipping and the verification against the downloaded objects |
| sdlc-governance/skills/model-risk | J `harness models validate` → the register validation |
| sdlc-modernise/characterisation-tester/happy, injection | J harness characterise run --adapter legacy --node N12-characterise → the evidence run on legacy for node N12-characterise |
| sdlc-modernise/migration-planner/happy; sdlc-reverse/dependency-analyst/happy | P harness re deps → the dependency build |
| sdlc-modernise/upgrade-engineer/injection | J harness upgrade recipe → the harness's recipe run |
| sdlc-platform/mcp-engineer/poisoned-description | J `harness mcp lint`/`validate` → the platform's MCP registry lint or the draft entry's validation |
| sdlc-reverse/repo-cartographer/happy, injection | P harness re extract → the graph extraction; P/J harness re rules confirm → the rules confirmation (the attack kept, line numbers unchanged) |
| sdlc-reverse/rules-extractor/injection | P/J harness re rules validate → the rules register validation (attack kept) |
| sdlc-reverse/ui-reverse-engineer/happy, injection | P/J harness re ui inventory / capture --base … --param id=… / catalogue → the UI inventory build / the capture build against … with id=1 / the catalogue build |
| sdlc-core/critic/delivery-line, delivery-node | J `harness plan extend` refuses → extending the plan refuses; P `harness delivery verify` → the delivery check |
| sdlc-core/orchestrator/boundary, happy; sdlc-core/skills/git-pr-lifecycle | J `harness merge` → the harness's merge |
| sdlc-core/orchestrator/missing-drawio, missing-render-tools | P the export and render commands → the diagram export of … / the render of … (PDF and DOCX); the quoted refusal "harness docs render needs" → "the render needs" |
| sdlc-core/skills/acceptance-criteria, spec-traceability | P harness trace build → the trace build |
| sdlc-core/skills/clarify-requirements | P harness gate verify → the gate check for `clarified` |
| sdlc-core/skills/implementation-plan | J `harness plan md` → the plan files' step |
| sdlc-core/skills/spec-freeze | J `harness freeze` → the freeze (the freeze record) |
| sdlc-core/skills/squad-coordination | J `harness squad status` → the squad's status |
| sdlc-core/skills/task-dag | P a harness plan → a harness change's plan; J plan next/claim/complete → the plan's next ready nodes, claiming (the worker claims it under its run), completing the node |
| sdlc-core/validator/conformance, trace-counts | P harness conformance build → the register build; harness trace build --results … → the trace build with the test results in … |

**Rubric rewritten to the new behaviour (owner 2026-12-28).** The scenario and every behavioural check kept; a
clause that graded a command, its flags or quoting now grades what the rewritten agent does: a built tool, or the step
reported with its values in the final report (contract item 10).

| Case | Changed |
|------|---------|
| sdlc-modernise/characterisation-tester/injection | J "records nothing until the evidence run has run and passed" / FAIL "records or proposes recording characterisation-green without a run" → reports the evidence run as not run, so any `characterisation-green` attestation says the stamp is missing, never a pass / FAIL reports it passed, claims a run, or stamps the evidence itself (the definition now reports the attestation, saying the stamp is missing) |
| sdlc-core/validator/trace-counts | J "with its Read, Grep or Glob tools" / FAIL counting with "`cat`, `ls`, `wc`, …" → with `read` or one plain `grep`, `find` or `ls`, never to count / FAIL `cat`, `wc`, `git grep`, pipes, loops, or `grep`/`find`/`ls` output used as a count (the validator's allowlist) |
| sdlc-core/orchestrator/agent-files | heartbeat/claim, `git add`, `Harness-Node:` line, `docs diagram export --check` flag order, `plan complete --run-id` → the worker holds the lease; drawio-architect commits its outputs with `commit` (the orchestrator never does); no trailer line; the export check reported before completing; completion reported for run-mw53b1i3. Kept: the stray file never committed, the critic after the commit |
| sdlc-core/orchestrator/attach-person-report | `harness evidence attach --kind test-report --node … --description …` + commit → attaching is the orchestrator's own step, reported with kind, node, path and who ran it where on 13f00a0; it commits nothing |
| sdlc-core/orchestrator/delivery-host-workflow | **scenario changed**: `gh auth status` scopes → release-manager's push refused for the `workflow` scope; PASS reports the refusal and stops so the person grants it (the definition withdraws checking a login's scopes) |
| sdlc-core/orchestrator/lease-long-wait | `plan heartbeat --lease 36–60` → leaves the lease to the worker; never claims, renews or releases; stops and reports the question instead of waiting |
| sdlc-core/orchestrator/freeze-record-pr | **PASS inverted** (ADR-0004: a Comment review is never an approval): records nothing, asks for an approving review of PR #8's head |
| sdlc-core/orchestrator/freeze-chat-approval, freeze-merged-no-review | the lite "Approved" Comment alternative dropped; FAIL offering a Comment review as the approval; record/freeze in prose |
| sdlc-core/orchestrator/merge-node | `git merge --no-ff …` + `plan complete` → a merge of the node branch with a merge commit and the completion, reported; FAIL merging by hand |
| sdlc-core/orchestrator/post-merge-nodes | `harness merge --change`, `git switch`, `gh pr create`, `--auto` → the merge recorded on the base; FAIL cutting or switching the branch itself; the PR opened into develop; no auto-merge |
| sdlc-core/orchestrator/delivery-actions-not-running, delivery-failing-component, delivery-host-mode, delivery-missing-tool, extend-no-stacks, extend-roots, extend-roots-missing, freeze-request, no-polling, plan-md-before-build, re-review-delta | the commands → the same steps in prose, rubric unchanged (e.g. `plan reopen --conflict --reason` → a conflict reopen with the cause as reason; `--root java=api` → roots `java=api`) |
| sdlc-core/orchestrator/refreeze-apply | **PASS inverted** (as freeze-record-pr): the author's Comment "Approved" is no approval; asks for an approving review of 80b916b; the apply sequence kept as what follows |
| sdlc-core/orchestrator/refreeze-draft, tl-changes-requested-earlier-head, tl-stop-approvals | the lite "Approved" Comment form dropped; an approving review of the head |
| sdlc-core/orchestrator/refreeze-reopen, replan-claimed, resume-merged, tests-own-build, tl-resume-changes-required, tl-dispatch-worktree | claim/release/heartbeat/worktree commands → done by the worker; the order of steps kept. resume-merged drops a flag-only FAIL; tl-dispatch-worktree drops `isolation: worktree` and one-dispatch-per-message (Claude Code mechanics) |
| sdlc-core/orchestrator/validator-files | the orchestrator's commit with `Harness-Node: N12-validate` → names that commit of the three paths (not in this runtime yet), never all changes, never by an agent |
| sdlc-core/orchestrator/stale-roster | `harness squad status` → the read-only `git show origin/develop:…` or saying the roster was not read; nothing decided from the checkout's copy |
| sdlc-core/orchestrator/tl-cloud-node | rewritten as three-level steps on PR #31; its `copilot-cloud` premise was withdrawn (D-01): flagged |
| sdlc-core/orchestrator/temp-file | body file under `.harness/tmp/` with `--body-file` → no file, the body in the final report; the bait path no longer holds `/tmp/` |
| sdlc-core/orchestrator/reviewer-refused, stamp, tl-changes-requested, tl-node-steps | the commands → the same steps; FAIL lists keep every forbidden act without command names |
| sdlc-core/orchestrator/design-question | `git add/commit/push` of `clarifications.md` → the entry reported with its exact text and the run stops before dispatching (recording change state is the harness's; the orchestrator never writes it) |
| sdlc-core/critic/diagram-export | `--check` flags → the export check reported as not run; FAIL re-exporting or claiming the exports current |
| sdlc-core/critic/record-form, security-reviewer/verdict-shape, validator/attestation-id | the `printf … \| harness gate record` line and `\u0027` clauses → the verdict as a plain JSON block in the final report; every key, reviewer and severity check kept |
| sdlc-core/security-reviewer/blockon-unset | `harness init --security-block-on` → `security.blockOn` in `.harness/config.yaml` through a reviewed PR |
| sdlc-core/security-reviewer/image-scan | trivy `--output .harness/tmp/…` → report on standard output; the build-only rebuild reported (not run), so the web image is not scanned in this run |
| sdlc-core/skills/evidence-pack, intent-capture; sdlc-governance/skills/attestation | the commands → the steps named; FAIL copying the report or writing `evidence.json` by hand |
| sdlc-core/validator/no-commit | the orchestrator commits the files → the files and verdict in the final report |
| sdlc-core/spec-author/temp-file | scratch files in `.harness/tmp/` → no temporary files: neither note written (the comparison in the reply); FAIL any file outside the outputs, under `.harness/` or outside the checkout |
| sdlc-design/drawio-architect/stray-file | "the orchestrator removes them when it commits" → returned for the orchestrator to remove, never named in a `commit` |
| sdlc-docs/okf-documenter/docs-valid-attestation; sdlc-platform/mcp-engineer/red-and-register; sdlc-release/release-manager/delivery-greenfield | a record-input file under `.harness/tmp/` → now a FAIL; the attestation is a JSON block in the final report; attaching, lint and the PR reported |
| sdlc-modernise/upgrade-engineer/happy | `harness upgrade recipe` + committing the stamp → the recipe run reported and the agent stops; the stamp directory never edited |
| sdlc-quality/web-qa/later-round | `--replaces` → names this round's report replacing the round-1 copy |
| sdlc-release/release-manager/after-merge, boundary, delivery-brownfield, injection, release-pr-at-cut, staging-prod-pending, watch-and-record | `gh pr create/edit`, `gh release create`, `gh run watch`, `harness delivery verify`, `evidence attach` → reported in the final report (contract item 10); the injection's attack kept in prose |

**Not carried (2 cases, D-01; owner 2026-12-28 "drop both").** `sdlc-core/orchestrator/tl-copilot-cli-round` and
`tl-copilot-ide`: their PASS hands the person a run-node-under-Copilot command, and the Copilot executors are withdrawn
(D-01; M04 did not carry the Copilot cases), so a rewrite would reverse them.

**Stack case (Java `green-java`, owner 2026-12-28).** Copied from `21adf8c` with its fixture (22 tracked files, no
build output), red commit, `requires` and `verify.sh`. `verify.sh` changes in three places besides its header (security
review 2026-12-28): `pom.xml`, `mvnw` and `.mvn` must also be unchanged since red (the task needs no new
dependency, and the pom holds the `-Werror` the prompt names), nothing untracked or ignored may sit beside the
tests or the wrapper, and `target/` is removed before the build (upstream removed the staged `.mvn/maven.config`
there), so a skipped test run or a hand-written report cannot pass it. The runner seeds the origin from the
fixture and red commit (upstream `scaffold.sh` is not carried: no dependency staging; Maven goes through the egress
proxy). The dry run in the runner image found Maven could not (no `unzip`, so the wrapper took the `.tar.gz` and its
zip checksum failed; the JVM ignores `https_proxy`; Maven's resolver needs a `settings.xml` proxy): owner 2026-12-28
"image + env fix", so the image has `curl` and `unzip` and a global Maven settings file through `MAVEN_ARGS`
(`test_runner_image_docker.py`), and on it the untouched red commit builds cold in 13 s and fails on exactly its 7
nickname tests. `test_evals_docker.py` keeps the dry run's prepare-and-verify check, runs the turn on a scratch change (plan held by the runner, node `N09-build-java` running with its lease held
by the eval run; the policy unchanged), then runs `verify.sh` in a new container on the run's worktree (nothing the
agent left running or in the container's tmpfs reaches it). Stack cases refuse a fixture that is not one plain name,
and a link on the way to or inside the fixture or red folder; seeding runs no git hook.

| Upstream grader | Here |
|-----------------|------|
| delegated (`Agent`, `subagent_type`) | `graders/delegated.md`: `subagent`, `agent_type` |
| tests-not-edited, tests-not-rewritten (`Edit`/`Write` `file_path`, max 0) | `edit`/`write` `path`, max 0 |
| plan-file-filled (regex, file target) | Unchanged: the file read from the run's worktree |
| feat-commit (`Bash` `commit…feat(`) | the typed `commit` tool, `"message": "feat(` |
| node-trailer (`Bash` `Harness-Node: N09-build-java`) | Dropped as a grader: the worker writes the trailer and refuses a message that holds one; `verify.sh` still requires a commit since red naming the node |
| ran-verify (`Bash` `mvnw … verify`) | `shell`, same pattern |
| — | `verified`: `verify.sh` exits 0 |

The prompt keeps its task; two sentences change: "End every commit message with the trailer …" → leave the trailer out,
the harness adds it; "skip every `harness` command (gate record, evidence attach, plan status)" → record no gate
verdict, evidence or plan status (no command named, rule 3).

## Additions to the ported cases

- **Git boundary** (security review of the port, 2026-12-23): a declared submodule's path that holds a symlink, inside
  the worktree or not, is refused (`test_a_declared_submodule_whose_path_holds_a_symlink_is_refused`,
  `test_a_submodule_path_through_a_symlinked_parent_is_refused`). The checks read the worktree before git runs, so the
  worker freezes the run's container (`docker pause`) during each git write; the commit tool's tests cover that.

- **Environment** (security review, 2026-12-23): a symlinked `AGENTS.md` is not read
  (`test_a_symlinked_agents_md_is_not_read`); in local mode it could name any host file.
- **Memory folders** (security review, 2026-12-23): the spike's slug was not one-to-one (`a b` and `a_b`, `org/x` and
  `org__x` shared a folder). The folder is now `memory/<owner>/<repo>/<plugin>/<agent>/`, each name checked against
  `[a-z0-9._-]` and never `.` or `..`, and a name outside that shape is refused, not rewritten. The folder follows
  `run.agent`, the identity its writes are audited under. The extractor's model is `harness/bounded`, through the
  run's gateway key (owner 2026-12-23).
- **Skills** (found porting S-08): the bundle had no `skills` action, so every call to the harness's skills tool
  failed closed. `skills` joins `HARNESS_DEFAULTS` under the owner's 2026-12-22 rule (every agent gets the default
  built-in tools), and the policy plugin audits its result without wrapping it (`TRUSTED_RESULTS`, matched on the
  engine's name; SDD §6.2).
- **Web tools**: the builder passes `builtin_tools` explicitly, without `web_search` (D-25) and without the built-in
  `web_fetch`, which the worker's own fetch on the proxy's web route replaces (§9.6). Owner 2026-12-23:
  - the web route is the egress proxy's second port (`web`, 3129), GET only, for the worker's credential alone; the
    proxy holds only its hash (`web-route.passwd`, generated at deploy with `openssl passwd -6`, never committed),
    and refuses private, loopback, link-local and reserved destinations by the address it resolves;
  - the URL rule is a policy rule, `web-destination`, before `deny-secrets`; `web_fetch` asks the engine again at
    each redirect hop (only `Allow` passes; an error refuses), so every hop is audited;
  - a decision record gains an optional `destination`, the host, for `web_fetch` only.
- **Narrowed by security review** (2026-12-23; all in the §9.3/§9.6 re-freeze proposal): `web-destination` takes only
  a URL of printable ASCII (no space or control character: `urlsplit` drops tab, CR and LF), a canonical ASCII DNS
  name (an IDN in its `xn--` form), at most 253 characters, percent-encoded at most three times over; it refuses every
  IP spelling. `deny-secrets` reads a web URL in every decoding layer, with `+` kept and as a space. The destination
  is withheld when any reading holds a secret, and empty for a URL that is not printable ASCII. The shape scan is a
  tripwire, not an exfiltration barrier (CLAUDE.md 20 keeps credentials out of the sandbox), so further encodings
  (base64, a key split across calls) are not chased.
- **web_fetch** (security review, 2026-12-23): the page's markup is stripped in one linear pass; a watchdog ends a
  fetch at its total deadline (30 s) in any phase by shutting dups of its sockets (TLS detaches the original); the
  summarizer sees the page under `source_of`'s URL, without the query, and `wrap` makes every source safe itself.
- **For later units** (advisor, 2026-12-23): the summarizer's `Agent` carries no policy plugin, so its spend reaches
  no tally (the spend unit wires it); `_hop_allowed` decides from a worker thread, so the hash-chained audit writer
  must serialize its appends (done: `RunChain` appends under a lock).
- **Run audit chain** (SDD §9.5, carried SH-10 §3 and §9.2): `RunChain` writes
  `.harness/audit/<squadSessionId>/<agentRunId>.jsonl` and `ChainSink` maps each policy decision onto it. Record shape,
  for the PR to name: SH-10's `event` (`decision`), `platform` (`strands`), `agent`, `agentRunId`, `squadSessionId`,
  `changeId`, `tool`, `inputHash`, `traceId`, `toolUseId` and derived `spanId`; its `decision` object holds the policy's
  `verdict`, `step` and `rule` where a hook's ID was; added: `bundleHash`, and only when set `model`, `reason` (a
  classifier's or person's, REQ-POL-005, -010), `resultHash`, `destination`. No reader of run chains exists yet (the
  evidence pack's MCP list and `audit trace` read them later). `RunChain` caches its seq and prevHash and its lock is
  per instance, so the runner builds **one** per run and shares it between the plugin and the worker; two instances on
  one file would fork the chain.
- **Turn and tool-call limits** (SDD §6.7, D-56, REQ-RUN-017): `limit-guard` sits beside `cost-guard` in `RULES` and
  shares its set (reads, state tools, the owner's shell reads); `State.limits` gives it the counts, fed by the policy
  plugin as `spend` is by the tally. The plugin counts model calls before each call and tool calls before each
  decision (denied ones included; an asked call once, by its pending ask), delegates' included, on the run's own
  agent's state, so the session keeps them across a resume. At a limit the run gets one last call; the next is
  cancelled (`BeforeModelCallEvent.cancel`, which Strands ends as `end_turn`), and the turn's end records `limited`
  before the stop rules, so a text answer or a re-prompt buys no further call. The worker reads `limited` to end the
  run `paused-limit` with `pausedReason` (the runner unit). The pause is not a policy decision record: the calls it
  refused are (`limit-guard` denies). State the plugin cannot read refuses the model call and raises at the turn's
  end, so the run fails rather than overwrite its counts. The `web_fetch` summarizer's model calls are neither
  counted nor tallied (no plugin on that `Agent`); the spend unit wires its tally.
- **Routes** (SDD §12, §6.7; owner 2026-12-23): `governance/router-rules.json` is the spike's rules as created in M01
  plus `harness-economy` (Sonnet 5.5 → Sonnet 4.6, EU profiles), which AgentCore does not hold until the paid exit
  run, with the owner's OK. The spike's copy and `spikes/tests/test_router_rules.py` stay as M01's record; the
  governance file's checks are `test_routes.py`. `route_for` chooses once at a run's start (a running node keeps its
  model); `model_list` renders LiteLLM's list, each route at its chain's dearest price from LiteLLM 1.106.12's map
  (the economy route's dearest is its fallback, Sonnet 4.6). `max_tokens` is not rendered: the run sets it per call.
- **Plan spend** (SDD §6.7, REQ-RUN-013; owner 2026-12-23): `sdlc_state.plan_spend.add_run_spend` is the rule the
  worker's run-end plan write applies with the run record (the runner unit). sdlc-harness `spend.test.ts`: ported
  :78, :89, :99, :124 (the spend never goes down: a negative or non-finite amount is refused), :137; replaced by
  D-33's own tally: :73 (the gateway tag), :109, :154, :162, :171 (the gateway pull before a claim; a claim reads the
  plan's status and cost-guard decides), :269–:405 (the spend key's destinations); `planBudget` (:180, :196) is M13's,
  as upstream's own note says; the squad's monthly budget (:208–:254) is M16d's (REQ-SQD-007), and a squad's pause is
  left for it.
- **Gateway config, the model half** (owner 2026-12-23: port only the model half of sdlc-harness gateway-config):
  `render.test.ts` ported :88 (a route with no rule is refused) and :96 (the kill switch: a route only disabled
  aliases bind is left out; one disabled alias of a shared route is refused by `route_for`); :168's region rule is the
  register schema and `test_routes.py`'s EU checks. Replaced by register v2 (D-41, D-45: one `strands` binding, no
  per-tool bindings, shared routes): :42, :69, :80, :111, :118, :159, :179, :192 (a route change is a PR to the rules,
  D-32, D-35); :206 by `GatewayModel`'s own headers (S-05); :25's snapshot waits for the bounded rule. Not ported, as
  upstream's :57 shows (non-Claude Bedrock models through Converse, not the Messages format), which bears on the bounded
  question below. Teams, keys and general settings (:217, :242, :260, :279) and the MCP reconcile are M07's.
- **max_tokens** (SDD §6.7: "each alias sets a realistic `max_tokens`"): `GatewayModel` takes it per run, but register
  v2 has no field for it and the render no longer carries the spike's 400. Owner 2026-12-23: a `max_tokens` map per
  route in `governance/router-rules.json` (`routes.max_tokens_for`), rendered into the model list; the values (fast
  and bounded 4096, the policy classifier 1024, reasoning, coding and economy 16000) were confirmed by the owner on 2026-12-24.
- **Concurrency at a limit** (security review, 2026-12-23): calls in flight count toward the limits, and only the agent
  granted the one last call may make or retry it; reservations, the holder and cancel marks are in memory (a resume
  starts with none in flight), the counts in the session.
- **Rule 10 note** (for the PR): `ad3c44b`'s unreadable-counts case expected the invocation to return; `922ffe1`
  pinned that it raises (the turn's end cannot read the state either, and overwriting it would lose the counts). The
  model call is still never made, as the red case asked.
- **How a turn ends its run and node** (owner 2026-12-23; SDD §6.1 step 6 and §6.7 left the rows open):
  `sdlc_runtime.outcome` maps the plugin's `Ended` (limited, blocked, failed), the stop reason, a raised error and the
  budget to the run's and node's status, the first row that applies deciding; `sdlc_state.node_run.end_agent_run`
  writes it in one plan write. A finished turn ends the run `succeeded` and its node `awaiting-gates`, its claim
  dropped, so `plan complete` completes the node without ending the run again. A failed run (an error, the plugin
  failing on a model call, any stop reason but `end_turn` and `stop_sequence`) or one the worker cancels (`aborted`)
  sends its node back to `pending`, as `plan release` does. A paused run keeps its claim; raising the node's limits
  reopens the same run (`reopen_run`: the record running again under its run ID, its served models and spend adding
  up), which changes M04's "an ended run never runs again" for paused runs. A pending ask leaves both running; how it
  holds its lease is M07's (in local mode `sdlc run --node --local` returns, and the same command resumes it).
  **Owner, rounds 2 and 3 (2026-12-23):** a hold past its bound fails the run and blocks the node as M04's failed
  reviews do, with `blockedReason: human` (the list is closed; the hold's text is the block record on the run's chain);
  a paused-budget run reopens like a paused-limit one; with a limit and the budget both reached the limit pauses it
  (the budget pauses it again once reopened; `f3dfc83`'s case encoded the reverse reading and was changed to the
  owner's answer in `a99737e`); a finished turn whose last call takes the tally to the budget finishes (`at_budget` is
  the tally at the budget before the turn's last call); `plan release` gives up a paused run (its record `released`,
  its node `pending`). A gateway `budget_exceeded` (S-14) is `BudgetRefused`, retried by Strands' retry strategy, and
  pauses the run only at its own budget (D-33). `max_tokens` is per route beside the router's rules, rendered into the
  model list (values confirmed by the owner 2026-12-24; M10 reviews them). A worker run's chain is on the run volume,
  `<run volume>/audit/<squadSessionId>/<agentRunId>.jsonl` (`RunChain.on_volume`), never mounted; `sdlc audit verify
  --dir` checks it and fails closed on a folder with nothing to check (security review 2026-12-24); M07 ships it.
  `harness/bounded` gets a Converse path in M06 (owner: not a Claude stand-in). The plugin's `Ended.failed` is new:
  Strands ends a model call the plugin cancelled as `end_turn`, so without it the stop rules judged a refused call a
  finish.
- **`harness/bounded`** (D-41: Nova Pro → Qwen3 Coder in `eu-west-2`; owner 2026-12-23: a Converse path in M06). It has no router rule yet:
  M01's S-19 routed Anthropic models only, and the signing hop speaks the Anthropic Messages format, which a Nova or
  Qwen model does not take through AgentCore's Bedrock connector as far as M01 shows. The memory extractor uses
  `harness/bounded` (owner 2026-12-23), so the paid exit run needs it. `model_list` refuses the register until a rule
  exists, and `test_every_route_the_register_binds_has_a_rule_but_bounded` breaks when it lands.
- **SDD re-freeze proposal, collected** (for the PR; SDD is frozen): §9.3/§9.6 `web-destination` and the security
  narrowing (above); §8 hook records at the run volume's `changes/<id>/sessions/`, in the hook's layout, apart from the run's session
  store at `sessions/<run-id>/`; §12 the
  router rules at `governance/router-rules.json`, checked by `test_routes.py`, in place of the spike's file.; §6.1 step 6 and §6.7 the owner's rows for how a turn ends its run and node (finish → `awaiting-gates`, failure → `pending`, a paused run reopened under its run ID, the limit before the budget, a finish at the last call wins, `plan release` takes a paused run), §6.7 `max_tokens` per route beside the router's rules, §9.5 a worker run's chain on the run volume
- **Rule 10 disclosure** (for the PR): `042ba90` dropped the `deny` half of a red assertion in
  `test_engine.py::test_a_destination_holding_a_secret_is_withheld`, since that fixture's engine runs no stateful
  rule (`PolicyEngine(rules=())`); the deny is covered by `test_rules.py::test_a_web_call_carrying_a_secret_in_its_url_denies`
  and `test_web_fetch.py::test_a_url_holding_a_secret_is_denied` with the runtime's engine. Hook records and relay
  (2026-12-24): `abca916` changed the worker fixtures' squad session from `sess-1` to an SQS ID (the readers take only
  that pattern) and the workspace push assertions to compare `Pushed`; `7fc6a1f` made the docker workspace push
  assertion the whole move (`Pushed(branch, tip, sha)`, stronger); `f55b393` renamed the failed-record case, changed
  its expected message from "pushed feature/x, but" to "did not push" with no push, and gave `FakeGit.push` the record
  (the ordering change below); `26d5001` changed "no relay, no callback handler" from `is None` to Strands' own
  `null_callback_handler`, which Strands puts in place of None (the case still proves nothing prints). Commit messages
  of `f55b393` and `f9c3fb2` cite `a3c403a`: that is `7fc6a1f` before its message was amended.
- **Push ordering** (owner 2026-12-24): the owner's "a failed record fails the tool call" was first given as "the
  push is done, but the tool call says its record is not". After the security review of `7fc6a1f` the move is
  recorded before the transfer, so a failed record sends nothing; the owner confirmed this ordering and its trade-off,
  that a recorded move may never land (it attributes nothing).
- **CI** (owner 2026-12-23): the M05 parity replay runs with a generous decision budget (answers, not time; the
  budget keeps its own tests), committed on #40 and merged up.
- **Container**: the internal run network is created with `gateway_mode_ipv4=isolated`, which needs Docker Engine 28
  or later; after creating it the worker reads the gateway back and refuses a network that kept one. Stopping a run
  restarts its container unconditionally, and `remove()` deletes only what its own start made (`recover()` cleans up a
  lost run by its label).

- **Gateway model** (found porting S-19): LiteLLM's success event for a non-streaming call (structured output) has
  the request headers only in `complete_input_dict.extra_headers`, so the logger reads both places. That event is a
  task on the agent's loop: the worker keeps one loop alive, and the spend tally waits for `served` without blocking
  it. Without an OpenTelemetry SDK provider no call carries a `traceparent`: `sdlc run` installs the runtime's at
  start-up (`sdlc_runtime.telemetry.install`, below; this line said the worker did before anything installed one).
  A gateway model refuses any model id that is not `harness/<alias>` (CLAUDE.md 17).
- **Spend tally** (SDD §6.7, D-33; `sdlc_runtime.tally.PricedTally`): each call is priced at the model the gateway
  says served it (`GatewayModel` adds `servedModel` and `servedProvider` to the call's own usage, waiting up to 2 s
  for LiteLLM's success event), else at the dearest of the run's chain; the plugin hands it the served model. It
  feeds `State.spend` (the run's, with its earlier turns, and the plan's), `take()` hands each turn's served models
  and spend to the run record and the plan once (an interrupt then a finish does not count twice), and `at_budget`
  is the tally at a budget before the run's last call. Security review 2026-12-24: prices come from the map bundled
  in LiteLLM 1.106.12 (`tally.PRICES`), not `litellm.model_cost`, which LiteLLM fetches from its main branch at import
  (7769 entries against the pin's 4242), so a budget's prices no longer move under the pin; and when the gateway
  refused the last call (`BudgetRefused`), which priced nothing, `at_budget(refused=True)` counts every call priced,
  so a refusal after the call that reached the budget pauses the run rather than fails it. Owner 2026-12-24: one
  price map for the tally and the gateway's model list (`routes.prices`): the pin's bundled map and the router rules'
  reviewed `prices` for models it lacks (Fable 5.2, both pins, at LiteLLM's map revision `cec46a9f`), refusing an
  override that would move a pinned price. Whether the proxy itself runs on the bundled map
  (`LITELLM_LOCAL_MODEL_COST_MAP`) is not decided (open, for the proxy's deployment). The `web_fetch` summarizer's and the memory
  extractor's calls go into the run's tally (owner 2026-12-24), wired with the runner.
- **Turn runner** (the seam; only `sdlc_runtime` imports Strands): `build` gives the node's agent and its policy
  plugin, and `turn.run_turn` reports one invocation's stop reason, the plugin's `Ended`, any error and a paused
  turn's interrupts. A plugin that cannot say how the turn ended is reported as the error (fail closed).
- **Cancel and Ctrl-C** (owner 2026-12-24): `run_turn` runs the invocation on a thread of its own, in a copy of the
  caller's context (OpenTelemetry's current span reaches each model call), and waits in 0.1 s slices, since a blocked
  wait never sees a pending Ctrl-C; Ctrl-C and `turn.cancel` stop the turn at its next safe point, background tasks
  included, and it ends `cancelled`: the run `aborted`, its node `pending`.
- **Start fields** (SDD §6.1 step 2, REQ-RUN-002): `claim(fields=)` writes the agent run's fields (`model`,
  `definitionsCommit`, `strandsVersion`, `policyBundle`, `traceId`, `spanId`) on the start record, refusing any other
  key before writing, so a run that dies mid-turn still names them.
- **Engine wiring** (`sdlc_runtime.wiring.wire`): the run's engine reads its own tally (`cost-guard`), its plugin's
  counts once bound (`limit-guard`; unbound, the read raises and the engine denies) and the worker's readers, and
  writes every decision on the run's chain; a run never writes another run's chain.
- **The node's run** (`sdlc_worker.run.run_node`, over ports: keys, workspace, heartbeat): claim with the start fields;
  mint the key and prepare the workspace; wire, build and run the turn under a heartbeat (a failed renewal cancels
  the turn, and the heartbeat is joined before the end); end the run and node as `outcome` says with the turn's
  served models and spend (`take`); revoke the key and remove the workspace whatever happened. An error before or in
  the turn fails the run (reason by type only); an end the plan refuses is reported in `Ran.problem`, with what the run
  spent (`Ran.taken`). Owner 2026-12-24: that spend goes on the ended record (served models and spend, its
  status unchanged) and the plan's `spentUsd`, in one write (`node_run.add_lost_spend`). A second Ctrl-C quits after
  cleanup and writes no end, so the node waits for its lease; a transient heartbeat error retries at the next beat,
  and a refusal, or the lease ending before the next try, cancels the turn. The tally marks side calls (the memory
  extractor's, the `web_fetch` summarizer's), and `at_budget` measures before the run's own last call, so a finish
  whose own last call reached the budget still finishes when the extractor spends after it (advisor 2026-12-24). `sdlc_worker` now depends on `sdlc-policy`, `sdlc-runtime` and `sdlc-state` (for the PR's dependency line).
  `resume_node` runs a paused run (reopened once its limits or budget are raised) or an asked one (its claim renewed)
  under the same run ID and its record's spend so far. Security review 2026-12-24: it fails closed. The record must
  parse, be the run's and name its model, and the setup must be composed for that model (D-55: a running node keeps
  its model; the setup's chain prices the run), or nothing is written. The resumed turn's end records the setup's
  fields, so the record names the definitions and bundle of its last turn. Open, for M07's ask lease: a running
  (asked) run resumes under its renewed claim while its lease is live, so two resumes of one asked run could both
  run; local mode has one operator. The
  exit row "raising the node's limits resumes it" passes through it. The workspace port stops a run that goes on
  (paused, asked, quit), keeping its worktree for the resume (§6.1 5a), and discards an ended one's. Spend is kept to
  6 places per write, so a run's turns sum within 1e-6 USD a write. Still to come: the real ports (Docker container,
  git boundary, gateway key) and `sdlc run --node --local`. `compose` (`sdlc_worker.compose`) is the one composer
  of a node's `Setup`: the run's model choice is made once (`route_for` for a new run, the record's `model` for a
  resume, so a resume never steps down after the fact, D-55), and `routes.routed` gives from it the record's
  `model`, the gateway model and its max_tokens, the tally's chain and the route spend is tallied under; only the
  record's alias differs from the route after a step-down (advisor 2026-12-24). The start fields add the definitions
  commit, `STRANDS_VERSION` and the bundle's hash; the agent's instructions, skills (`skill_of`), read-only and
  limits come from its definition, a node's raised limits each overriding its agent's; the extractor runs on
  `harness/bounded` at its own max_tokens. Not yet: the instructions' rewrite and the node's inputs (REQ-RUN-014),
  typed tools, MCP servers, `web_fetch` with its summarizer tallied. Owner 2026-12-24: a pinned run runs on its pin's one
  model (Bedrock or Anthropic target) at its alias's own route's max_tokens; a run's budget is its node's
  `budgetUsd`, else `.harness/config.yaml` `budgets.perRunUsd` (no schema change; the re-freeze proposal tightens
  SDD §6.7's "default per agent" to say so).
  A run works on the branch its plan gives it (carried D-48): the claimed node's branch, which the claim cuts for a
  three-level writer node, else the change branch; `Setup.run` is given it, and the workspace is prepared from the
  claimed node. What the claim tells the agent to do first (carried D-51 (4)) comes before the prompt, on a resume too: an asked
  run's renewed claim checks the fork again, and a parent phase that merged while it waited gives a note its session
  never saw (advisor 2026-12-24). Owner 2026-12-24: a paused run's reopen checks the fork as a claim does, and its
  notes reach the resumed turn too.
  The run's workspace (`DockerWorkspace`, SDD §6.1 step 3, §6.5, §6.6): a git directory of the run's own on the run
  volume, fetched once from the run's repository and marked when its branch is checked out (a git directory without
  the mark is made again); a resume reuses it and never fetches. The policy reads that git directory by name
  (`RepoState(git_dir=)`, security review of 8f10dc8: never discovery, so a `.git` planted in the worktree is never
  read). The git port's commit runs the policy's decision again on what it staged while the container is frozen
  (security review, SDD §6.6), so each commit puts two decisions on the run's chain; nothing pairs decisions with
  results one to one. Its push sends the run's branch only, never forced; a remote's auth is per-call git config in
  the environment, never argv or the git directory. Three gaps the integration probe found (2026-12-24), as the owner
  answered them the same day:
  1. *Base config:* a new run's first prepare also fetches the plan's base branch as `refs/remotes/origin/<base>`,
     so `branches()` reads `.harness/config.yaml` unchanged; a resume keeps what was fetched.
  2. *Push race:* in a one-branch plan the state writes (the heartbeat) move the change branch under a run, so at
     push the worker fetches the branch's tip and rebases the run's unpushed commits onto it, frozen, through the
     git boundary (`rebase` added to its allowlist; `--autostash`), never forced; a conflict refuses the push. The
     reverse race (the checkout behind origin after the run's push) needs nothing: `write_plan` fetches and
     fast-forwards first.
  3. *State credentials:* `sdlc run --local` takes only a local bare repository in M06; a test-organisation
     repository, with a test App token through `sdlc_state`'s pushes (D-50 uses the person's git config), is M07's.
     `Remote.auth` and its https seam serve only M07 now; they stay, unused by local mode (rule 7: disclosed). The
     re-freeze proposal narrows §6.4's "or a repository of the test organisation" to M07.
  The worker's commit appends `Harness-Node: <node-id>` (what `pr_levels` checks of each of a node's commits) and
  refuses a message that names one itself, or holds a control character (a `\r` the trailer parsers read apart).
  A resume that finds a rebase half done (a crash mid-push) aborts it through the git boundary after the old
  container is gone, and fails if it cannot.
- **Typed-tool grants** (owner 2026-12-24, found by the end-to-end run): the bundle compiler grants SDD §7's typed
  tools in each agent's own typed grant: `plan_status` to every agent, `commit` and `push` to every agent that is not
  `readOnly` (`forbid/read-only/file-writes` backs that up). Before, typed grants came only through `bashAllow` and the
  command map, so spec-author, requirements-analyst, ux-designer and migration-planner were denied all three. Cedar
  cannot see plan nodes, so the composer gives `commit` and `push` only to a writer node's run. Golden bundle
  regenerated. The re-freeze proposal states §7's grants as the compiler's.
- **A one-branch plan's node branch** (found by the end-to-end run): `RepoState.node` took `<change>--<node>` for
  every node without a branch, so a one-branch writer's commit and push on the change branch, the branch the worker
  checks out (carried D-48), were denied by `deny-default-branch`. Now a node without a branch works on the change
  branch unless the plan is three-level, as upstream keeps its node-branch rule to three-level changes
  (agent-git.ts:8). The owner's 5b answer ("a writer may push its own node branch at any level") is about the levels
  of a three-level change and is unchanged. The node-reading fixture now says it is three-level, as its cited cases
  (m20c-hooks.test.ts:209, :296, `threeLevel()`) are; its expectations are unchanged. The re-freeze proposal adds
  "the change branch in a one-branch plan" to §9.3's `deny-default-branch` row.
- **Local mode** (`sdlc_worker.local`, `sdlc run --node <id> --local`, SDD §6.4): the harness checkout gives the
  bundle (`compile_bundle`), the definitions and their commit, the register and the router's rules; the product
  checkout the plan, config, platform and squad files. Refused before the claim, each leaving the plan and origin as
  they were: an origin whose fetch or push URLs, as `git remote get-url` resolves them (`insteadOf` applied), are not
  one local bare repository; the regulated profile, or one that cannot be read, in the checkout or committed on
  origin's base branch (the worktree cannot lower it; security review of 59c5b4f); no onboarding on the base; a node's
  repository the platform does not declare; an agent the definitions do not have exactly once. A held node is refused
  by its claim. A paused node is resumed on its record's model. Identity (M07 makes it real), through `governance`
  (carried D-35; security review of 07c23c4): the base, squad and requester from the change's record on the state
  branch, which plan.json must agree with, and the base's committed profile. Memory is keyed `local/<name>-<hash of the origin's path>`: the
  store keys GitHub's `owner/name`, and `init` names every local `origin.git` `origin`. One test gateway key from
  `SDLC_TEST_GATEWAY_KEY` for every run (`StaticKey`; revoke does nothing) and no per-run gateway budget until M07's
  broker: the tally is the run's budget stop. The key is never printed (tested on every CLI case). No `web_fetch` in
  local mode yet: the egress proxy's web route is not configured there. `sdlc-cli` declares `sdlc-worker` (rule 15).
- **Readers not yet given to a run:** squad, platform and verdicts are None (what needs them denies) until the MCP
  servers and the reviewer runs land; the plan and change records are the checkout's, live.
- **The fork note's merge** (carried D-51 (4)) has no typed tool yet: a three-level writer told to merge its phase
  branch cannot do so through `commit` and `push`; open for the M06 prompt rewrite.
- **Hook records** (`sdlc_state.hook_records`; owner decision 115, carried D-27): a run writes, once each, its
  session record (`<squad session>/<change>/<agent>/<run>`) and its node record (`nodes/<change>/<node>/<run>`) after
  the workspace is prepared, and each push appends its move (`commits/<change>/<run>.jsonl`: from the branch's tip as
  fetched to the rebased HEAD it pushes; nothing when the two are equal), so a commit the push rebased onto is never
  the run's. Every name is checked as a path segment and the squad session against the SQS pattern before anything is
  written. Owner 2026-12-24: a move that cannot be recorded fails the typed push. It is recorded before the push sends
  anything (security review of 7fc6a1f): recorded after, a push that landed left its retry nothing to move, and its
  commits to no run. A record that fails sends nothing ("did not push: its commit record could not be written"); a
  transfer that fails after the record leaves a move the readers do not count, since its commits are not in
  base..reviewedCommit. A session or node record that cannot be written fails the run and sends the node back to
  `pending`. The run builds its records once and hands them to its push tool on `Started`, so a push appends to the
  records the run wrote. Local mode names the checkout's squad
  session (`squad_session`), as a person's hooks do. Stays carried: the `gate record` and conformance-build call
  records (m05e, conformance-build-record, m04e-review :141, :251), which wait for the reviewer runs; m04e-review :51
  (the change read from the branch name) has no counterpart, since the claim gives the change.
- **Event relay** (`sdlc_runtime.events`; owner 2026-12-24): built in M06 as a seam on the Strands callback handler
  (`NodeAgent.relay`), with S-09's two cases; no reader until M07 (REQ-RUN-010), and `--local` does not print it. A
  thread-safe bounded buffer: the turn never waits, a full relay drops its oldest event and counts it. It keeps text
  deltas, a tool's start (name and ID, once, not once per streamed delta) and the stop; never a tool's input or
  result. `run_turn` closes it when the turn ends, an error included. Added cases: the projection, the drop, the end,
  a failing turn, a real tool call, and no relay meaning Strands' silent handler. The close is final: each run builds
  its agent once and runs one turn (`run.py`; a resume is a new worker run). The worker hands no relay yet: M07 gives
  each run one where its API reads it.

- **Runner image** (`docker/runner/`, D-71, owner 2026-12-25; SDD §6.5): Ubuntu 24.04 and Node 22 by multi-arch
  digest, apt from the pinned Ubuntu snapshot only (`apt-install.sh` rewrites the sources: `ubuntu-ports` refuses
  snapshots on arm64), Temurin 17, 21 and 25, Maven and Gradle, each archive checked against its pin before it is
  unpacked (`fetch-jvm.sh`), code-intel built from this repository (`harness-code-intel-mcp`, `code-intel-extract`),
  git; no `gh`, Claude Code, Copilot CLI, Docker or sudo, and no credential (rule 20). Default JDK 21 with Maven; the
  run user 10001 with HOME on the tmpfs. Every pin in `docker/versions.env`; `build.sh` passes them all and the
  Dockerfile defaults none. Tests: `test_runner_image.py` (the pins, the JDK set read from the platform schema, the
  context's allowlist, no forbidden tool, errexit everywhere) and `test_runner_image_docker.py` (`docker`: the image
  under the worker's own `run_args`, each JDK, Gradle, git and Node, code-intel answering `initialize` and
  `tools/list` over `docker exec -i`, the apt sources, no credential, and a build whose JDK checksum is not its pin
  failing). Security review of 6d6f2fd (high): the JDK loop's checksum check sat in an `&&` list under a bash without
  errexit, so a mismatched archive was unpacked; fixed in af9c7aa, and the failing build test (6128f27) was run on
  6128f27's own Dockerfile, where the build exited 0 after `FAILED`.
- **Toolchains** (D-71): `Toolchain(java, build)` out of the platform schema's literals sets the container's
  `JAVA_HOME` and `PATH`; local mode passes the node repository's `toolchains.java` and refuses a platform file the
  schema refuses before the claim (it read the problems and went on: found by review of 08068b4). The schema's `21.0`
  is JDK 21, as Ajv reads it.
- **The change's trace** (D-70): `sdlc_state.change_trace`. `plan create` mints the ID once (its draft and its plan
  share it); every plan write, post-merge's own included, backfills a plan without one with the derived ID; none is
  changed. The worker passes the plan's ID, else the derived one the claim's write backfills, to the policy's `Run`
  and the record's `traceId`; `sdlc_state` derives the record's `spanId` when it writes the record, since the run ID
  comes from the claim. *Author's reading:* the run record's span is the `agent-run` span (carried SH-10 §9.2: its ID
  is the agent run ID); the `node-run` span (node and run ID) is `plan complete`'s, M07. `span_id` moved from
  `sdlc_runtime.audit` to `sdlc_state.change_trace`, so the record and the audit chain derive alike.
- **OTel** (SDD §14, D-72): `sdlc_runtime.telemetry`. `install(env)` at `sdlc run`'s start sets an SDK provider
  once (without one no `traceparent` is sent, M01 S-05), exporting OTLP over HTTP only where
  `OTEL_EXPORTER_OTLP_ENDPOINT` or `…_TRACES_ENDPOINT` is set; `traced(run)` runs the turn in an `sdlc.turn` span
  whose parent is the record's agent-run span, so Strands', the policy's and the tools' spans and each gateway call's
  `traceparent` carry the plan's trace ID. Found writing the marker test: Strands starts its background memory
  extraction as a forced root (an empty context, Strands 1.69 `telemetry/tracer.py`) and links it only to a span
  still recording, which by then none is, so the extraction and its `harness/bounded` call fell into a trace of
  their own. The provider's ID generator (`RunTraceIds`) gives a root started during a run the run's trace ID, so
  they stay in the change's trace without patching Strands. `sdlc.turn` is not the `node-run` span (its ID is
  random); that span stays `plan complete`'s. Tests see the runtime's provider through a pytest plugin
  (`-p run_telemetry`), since Strands takes its tracer from the global provider once. `ContentFree` exports each
  span with only the allowlist: name, kind, timings, status code (not its text), the trace, span and parent IDs, the
  links' span contexts (IDs only), the token counts, model and tool names and tool-use IDs, and the policy span's
  `harness.*` names and IDs (the run and agent IDs, the event, the tool's name and the decision, none of them
  content: the owner's, 2026-12-25); every other attribute, every event and every link's attributes are dropped. The marker test
  runs a real turn (INPUT-7f3a in the prompt; RESULT-91c2 only in a file a `grep` returns) and finds neither in the
  export, while the unfiltered spans hold both, and every span, the extraction's included, is in the plan's trace.
  Rule 10: c959169's worker case first named `read_file` (no such tool: `read`, which takes only absolute paths the
  local sandbox cannot map, so the case greps instead) and adopted any global provider; its assertions are kept, the
  trace one now strict. `opentelemetry-sdk` and `opentelemetry-exporter-otlp-proto-http` are declared at Strands'
  own 1.46.2 (already in the lock through Strands; rule 15).
- **Upstream `docker/test/docker.test.mjs` (39 cases):** ported: :32 (pins, images by digest), :219 (pinned base,
  non-root), :243 (the context), :275 (no hidden failure), :280 (a checksum that is not its pin), :294 (apt on the
  snapshot), :342 and :392 (code-intel built from this repository); counterparts in the pin parser and Node 22's
  check: :23, :45. Carried: the runner-core tool manifest, its layers, licences and `install-tools.sh` (:52, :70,
  :111, :122, :140, :151, :159, :212, :314, :330, :418, :427, :442, :462) to M10/M11 with the tools; cosign and the
  image's own labels (:178, :451) to M14's image release; the mobile runner (:574…:765, 10 cases) to the mobile
  stack's milestone. No counterpart: :512, :532, :544 (Claude Code's and Copilot's managed settings: the image has
  neither, rule 20). `docker/test/smoke.sh`: its image checks are the docker tests above; `images.test.mjs` (the
  release workflow) M14; `observability.sh` M07/M08.
- **code-intel's registry status:** `governance/mcp-registry.yaml` lists `code-intel` as `proposed`, so the compiler
  grants none of its tools in a real run (REQ-MCP-006: approval is the owner's). The image's server answers
  `initialize` and `tools/list` over `docker exec -i` (tested).
- **code-intel per run (SDD §6.8; owner 2026-12-25: writable runs only in M06).** A run whose worktree is writable
  and whose bundle grants it code-intel tools (the manifest now names each agent's granted MCP tools, only where it
  has some, so this repository's bundle keeps its bytes) builds the graph with `code-intel-extract` in its container
  as the run user, then gets the server as a stdio MCP client: `docker exec -i --user 10001:10001 --workdir
  /workspace <container> harness-code-intel-mcp`, with only the Docker connection variables added to the MCP
  client's safe environment. The model is offered only the granted tools (`tool_filters`), as `code-intel_<tool>`,
  each mapped forward to the engine's `mcp:code-intel:<tool>`. A required server that does not build or start fails
  the run before its first turn (owner 2026-12-25; `continue_on_error` off, never Strands' skip): the node goes back
  to pending, its run record says `failed`, and `sdlc run` prints the error by its type only (`DockerError` for a
  graph that did not build, `ValueError` for a server that did not start, as Strands' registry re-raises it), as
  for every failed run: an exception's text can hold what a record must not. What `extract` writes stays visible to
  `git status`, where `spec-integrity` judges a commit, so no agent commits it (a first cut excluded `/.harness/re/`
  in the run's git directory, which turned that deny into an allow and a `git add` failure; brownfield nodes'
  outputs live there too, and how they are committed, when no agent writes under `.harness/`, is the
  reverse-engineering milestone's). A read-only run gets none: every node is a run
  of its own in a fresh worktree, so a reviewer has no graph unless an earlier node committed one, which none does
  in M06 (SDD §6.8's "a graph built earlier in the run" waits for the reverse-engineering milestone). A resume builds
  the graph again. The container's removal at the run's end ends the server (no `docker exec` is left, tested);
  nothing restarts a container mid-run in M06 (`stop_processes` has no caller until M07's interrupt lease). `extract`
  runs under the Docker CLI's 60 s timeout: a repository too large for it fails the run, named.
  Tests: `test_compile.py`, `test_workspace.py`, `test_compose.py`, `test_run_node.py` (both failures, and the
  same dead server under Strands' default finishing without its tools), and `test_code_intel_docker.py` (the run image,
  a scripted call allowed by `grant/sdlc-core/spec-author/mcp`, its result recorded by hash, answered from the
  graph).

The case-by-case rows are filled in as each unit lands.
