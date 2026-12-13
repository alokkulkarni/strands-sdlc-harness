---
title: Clarifications log
status: v1.2 — frozen (F-003, M04, D-54)
---

# Clarifications log

Decisions the owner (@alokkulkarni) made before the spec, and the questions still open. A decision here
binds the requirements, the SDD and the ADRs; changing one needs a new entry that supersedes it.

## Decisions (2026-12-11; D-12…D-22 from the PR #1 review, D-23 from the PR #2 work)

| ID | Decision | Binds |
|----|----------|-------|
| D-01 | Strands replaces Claude Code and GitHub Copilot entirely. There is no IDE route: every change is started and followed in the console, the `sdlc` CLI or a GitHub Actions workflow. | ADR-0001, REQ-RUN-* |
| D-02 | Build a new repository rather than extend sdlc-harness. sdlc-harness (commit `21adf8c`) is the source of the carried content; its own future is Q-02. | ADR-0001 |
| D-03 | Python backend on the Strands Python harness (`strands-harness`); TypeScript console. | ADR-0002 |
| D-04 | Change state stays in git files under `.harness/`, as in sdlc-harness (its ADR-0003). The server holds no change state of its own. | ADR-0003, REQ-STA-* |
| D-05 | The approvals that count (spec freeze, PR merge, release) are GitHub reviews and environment approvals; branch protection enforces them. The console shows them and links to them. | ADR-0004, REQ-APR-* |
| D-06 | Carry over from sdlc-harness: the agent prompts and skills, the gate and policy rules, the evals and fixtures, and the `code-intel` MCP server. | `carry-over.md` |
| D-07 | Hosting: local Docker (Compose) first, then Kubernetes. | ADR-0007, M14, M15 |
| D-08 | v1 users: one squad, with SSO sign-in and roles. Designed so more squads can be added later. | REQ-CON-001, REQ-SQD-* |
| D-09 | Model traffic goes through the central gateway (LiteLLM, Amazon Bedrock in `eu-west-2` with EU geographic profiles), carried from sdlc-harness D-19. | ADR-0009, REQ-MDL-* |
| D-10 | Console edits to agents, skills, MCP servers, models and permissions open pull requests on this repository; nothing changes until the PR merges. | ADR-0008, REQ-CON-007 |
| D-11 | The repository is `alokkulkarni/strands-sdlc-harness` on GitHub (answers Q-01). | README, PR |
| D-12 | Proposals P-01, P-02, P-04, P-05, P-06 and P-07 are accepted (PR #1 review). | see each proposal |
| D-13 | P-03 is rejected: the Strands harness defaults stay on — long-term memory, the generalist subagent, the programmatic tool caller, background tasks, `web_search` and `web_fetch`. Web search results never change an agent's instructions: they are data. | ADR-0010, REQ-RUN-003, REQ-POL-009 |
| D-14 | sdlc-harness is a separate repository; this project never changes it (answers Q-02). | D-02 |
| D-15 | At most 2 node runs in flight per squad (answers Q-03). | REQ-RUN-012 |
| D-16 | Run-local state is kept until the change PR merges into its base branch, or the change is abandoned, then deleted (answers Q-04). | REQ-STA-002 |
| D-17 | A macOS build host is available in v1 (answers Q-05). | REQ-RUN-005, carried REQ-AGT-008 |
| D-18 | The identity provider and the group-to-role mapping are placeholders for now (answers Q-06). | REQ-CON-001 |
| D-19 | Multi-repository changes are in v1 (answers Q-07). | carried REQ-ORC-009, SDD §6.10 |
| D-20 | Three profiles: lite and regulated pause risky tool calls for a person; a new **smart** profile lets Strands' risk classifier decide instead, with no human tool-call approvals (answers Q-08). GitHub reviews stay the approvals of record in every profile (D-05). | ADR-0011, REQ-POL-005, REQ-POL-010 |
| D-21 | Public repositories have branch protection; private ones do not. For a private repository the harness enforces the gates itself (sdlc-harness's fallback), in the lite and smart profiles only; the regulated profile refuses it (answers Q-09). | ADR-0004, REQ-APR-005 |
| D-22 | Long-term memory is kept per repository and agent role, in a durable store outside every repository; maintainers can view and delete entries in the console; no gate reads it. | ADR-0010, REQ-STA-006 |
| D-23 | The smart profile keeps lite's gates, thresholds, merge policy and evidence; only the step-4 decider differs: Strands' risk classifier instead of a person, its decisions audited with its model and reason. Answered in chat on 2026-12-11, while D-12…D-22 were being applied (before PR #2 opened); no Q number. | ADR-0011, REQ-POL-010 |

## Decisions during the M01 spike (2026-12-11; D-24…D-36)

D-23 is logged above (PR #3); this table continues after it. The owner's
words are the decision. Where the author chose details (marked *author's choice*), the owner can change them.

| ID | Decision | Supersedes or excepts | Binds |
|----|----------|-----------------------|-------|
| D-24 | In the smart profile, a call that Strands' risk classifier flags goes to a person; the approval echoes the call's digest. Strands' classifier only flags, it does not deny. | Supersedes the "no human tool-call approvals" part of D-20 and D-23's "instead of a person": the classifier flags, a person decides a flagged call | ADR-0005, ADR-0011, REQ-POL-010, SDD §9.4, diagram A04 |
| D-25 | `web_search` is off in v1 until AgentCore web search is offered in `eu-west-2` (in the EU it is only in `eu-west-1`; the owner declined `eu-west-1` and third-party search). When it is turned on, it is the harness's AgentCore web search, run in the worker through the egress proxy. `web_fetch` stays on. | Excepts D-13 (and REQ-RUN-003) for `web_search` only | ADR-0010, REQ-RUN-003, SDD §6.2, §9.6 |
| D-26 | Repositories with git submodules are allowed in v1. Declared submodules are cloned by the worker into its own git directory and never entered by git in the worktree; undeclared gitlinks and nested repositories are still refused. | Replaces the S-13 spike's refusal of every gitlink | SDD §6.6, carried REQ-ORC-009 |
| D-27 | Model routing uses the Amazon Bedrock AgentCore Gateway (inference targets and rules, the "model router") **behind** the LiteLLM gateway. Agents still call LiteLLM with `harness/<alias>`; LiteLLM keeps per-run keys, budgets, tags and MCP grants; its routes go to AgentCore, whose rules pick the model for each task alias, with fallback. | Extends D-09 (the gateway is LiteLLM plus AgentCore) | ADR-0009, REQ-MDL-001, REQ-MDL-003, SDD §12 |
| D-28 | A person can override the model per run (in the run request) and per agent (in the squad file), only to models the profile and the run key allow, and the override is audited. Overrides are pins: `harness/pin/<model>` aliases, never provider model IDs. | — | ADR-0009, REQ-MDL-001, SDD §12, CLAUDE.md rule 17 |
| D-29 | The Anthropic API is a second provider, through the router's `anthropic` target (AgentCore's Anthropic connector; the key is in the AgentCore token vault, stored by the owner). It is reached **by pin only** (`harness/pin/anthropic/<model>`), never in a rule's fallback chain, because it processes outside `eu-west-2`. | Excepts NFR-008's default per pin binding | ADR-0009, REQ-MDL-002, NFR-008, SDD §12 |
| D-30 | Bedrock offers Claude Fable 5.2 only as a global cross-region profile. It is allowed in pins and in routed chains, and stays **first** for `harness/reasoning` (owner confirmed knowing reasoning traffic may then be processed outside the EU). Every other Bedrock model stays on an EU profile unless a new decision says otherwise. | Excepts NFR-008's default for that model | ADR-0009, NFR-008, SDD §12 |
| D-31 | Routed tasks use Claude Opus 5.5 and Fable 5.2 for reasoning and complex coding, with a new alias `harness/coding`; people override with pins (D-28). While the account cannot invoke Claude 5.x on Bedrock (agreement not yet available), the chains fall back to Claude 4.x. *Author's choice:* `harness/reasoning` = Fable 5.2 → Opus 5.5 → Sonnet 4.6; `harness/coding` = Opus 5.5 → Fable 5.2 → Sonnet 4.6 (the router allows two fallbacks). | — | ADR-0009, REQ-MDL-001, REQ-MDL-004, SDD §12 |
| D-32 | The model register keeps the carried role aliases (`harness/orchestrator`, `harness/critic`, `harness/coder` …); each alias's `strands` binding names one router task route (`harness/fast`, `harness/reasoning`, `harness/coding`, `harness/policy-classifier`), whose AgentCore rule holds the chain. A chain change is a change for every alias bound to that route, with their evals. | Extends D-27, D-31; changes the `models.yaml` schema (M03) | ADR-0009, REQ-MDL-001, REQ-MDL-004, SDD §12 |
| D-33 | Budgets and pricing: (a) each task route carries its chain's dearest price at the gateway, so the key's hard stop is conservative; (b) the runtime's own tally prices each call at the served model, or at the chain's dearest while the served model is not yet known; (c) a run ends `paused-budget` only when that tally reaches the budget, and a `budget_exceeded` below it is retried after the calls in flight finish. | — | ADR-0009, REQ-RUN-013, SDD §6.7, §12 |
| D-34 | S-01's SSH half and S-12 (the delivery sandbox), not run on the owner's machine, become entry spikes of M07 and M10. Until S-12 passes, the delivery check runs only in the product's own CI. | Amends M01's exit for those two questions | plan/build-plan.md, SDD §6.5, §6.9, REQ-RUN-005, REQ-RUN-016 |
| D-35 | A change to a router task route's rule is proposed and gated by a PR from the repository, like a `models.yaml` change: the bound aliases' evals pass and a platform approver approves. | Extends D-32 | REQ-MDL-004, SDD §12 |
| D-36 | A submodule is declared in the repository's `.gitmodules`. CLAUDE.md rule 17 stands unchanged: pins (`harness/pin/<model>`) are aliases. The edits the validator review applied for D-26 and D-32…D-34 are confirmed. | Completes D-26 | REQ-ORC-009, SDD §6.6 |

## Decisions for M02 (2026-12-11; D-37…D-40)

The owner's answers of 2026-12-11. Where the author chose details (marked *author's choice*), the owner can change them.

| ID | Decision | Supersedes or excepts | Binds |
|----|----------|-----------------------|-------|
| D-37 | Branch protection on this repository's `main`: a PR is required, the CI gates and `proposer-not-approver` must pass, and the rules apply to admins (*author's choice:* no force-push or deletion). No approving review is required while the owner is the only maintainer, except that REQ-POL-008 stays strict: a PR that changes `definitions/` or `governance/`, and a config-App PR, needs an approving review from someone other than its proposer, which `proposer-not-approver` enforces. The required review rises to one on every PR when a second maintainer joins. | Excepts a required approving review on this repository's other PRs while it has one maintainer | plan/build-plan.md (M02), SDD §11.3, REQ-POL-008 |
| D-38 | The owner creates the config App from a checklist (*author's choice:* installed on this repository only, checklist written in M02, its private key stored only when M07 needs it). | — | SDD §11.3, plan/build-plan.md (M02, M07) |
| D-39 | M02 enforces the import rule "`strands` only in `sdlc_runtime`" with import-linter. "`.harness/` writes only in `sdlc_state`" is enforced in M04 and "credentials only in `sdlc_worker` and `sdlc_api`" in M07, each when its code exists. | — | SDD §5, plan/build-plan.md (M02, M04, M07) |
| D-40 | The first freeze record (F-001) freezes `requirements.md`, `carry-over.md`, `clarifications-log.md`, `SDD.md`, `command-map.md`, `docs/sdd/carried/` and every ADR, carried ones included; the ADRs become Accepted. `plan/build-plan.md` and the diagrams stay editable. | — | `docs/requirements/spec-freeze.json`, CLAUDE.md rule 5 |

## Decisions for M03 (2026-12-11; D-41…D-46)

The owner's answers of 2026-12-11 at the start of M03. Where the author chose details (marked *author's choice*), the
owner can change them.

| ID | Decision | Supersedes or excepts | Binds |
|----|----------|-----------------------|-------|
| D-41 | Each role alias's `strands` binding names a task route by the kind of work the role does (*author's choice:* the assignment). `harness/reasoning`: `orchestrator`, `spec`, `critic`, `validator`, `re-rules`, `migration`, `analyst`, `designer`, `security`, `release`; `harness/coding`: `coder`, `tester`; `harness/fast`: `re-mapper`, `documenter`; `harness/policy-classifier`: the alias of that name (SDD §12). A fifth route, `harness/bounded`, serves the bounded-task aliases `tasks/bulk-summarise`, `tasks/classify` and `tasks/extract` with the carried non-Claude models in `eu-west-2` (*author's choice:* Nova Pro, then Qwen3 Coder), so carried REQ-MDL-006 stands. For `tasks/extract` this changes the primary model from Qwen3 Coder to Nova Pro, a model change whose evals run under REQ-MDL-004. The per-tool bindings (`claude-code`, `copilot-*`, `model-tasks`) are dropped and the register becomes version 2 (D-45); with them go carried SH-04 §2 rules 1, 2 and 6, and rule 3's region check moves to the route chains (§12 "Region"). | Completes and extends D-32 (a fifth route) | ADR-0009, REQ-MDL-001, REQ-MDL-004, REQ-MDL-006, NFR-008, SDD §12, §16, plan M03 |
| D-42 | M03 copies the carried agents verbatim and loads them against the carried agent schema. The Claude Code and Copilot-only fields (`executors`, `isolation`) are removed in M06 together with the prompt rewrite (REQ-RUN-014), which also gives the macOS need (today the `macos-host` executor) its own marker; that removal breaks existing files, so it is an ADR and an agent schema version bump (D-45). | Times SDD §16's agent row | SDD §16, REQ-RUN-005, REQ-RUN-014, REQ-STA-004, plan M03, M06 |
| D-43 | `code-intel` is carried with the five helpers it imports from sdlc-harness's TypeScript core (`readYaml`, `validateSchema`, `composeBuilds`, `findDelivery`, `isRootCompose`) and the schema they need vendored into `mcp/code-intel`, so it builds alone; CI builds both MCP servers and runs their tests. | Excepts SDD §16's "copy as is" | SDD §16, plan M03 |
| D-44 | `proposer-not-approver` runs on `pull_request`: GitHub blocks `pull_request_target` in public repositories by default (since 2026-12-02). The check script still comes from the base commit; the workflow file comes from the PR, so a person with write access could edit it or add a job of the same name, and the owner accepts that limit (`docs/setup/branch-protection.md`). The check's scope stays `definitions/` and `governance/`. | Completes D-37 | SDD §11.3, REQ-POL-008 |
| D-45 | A schema change that breaks existing files is an ADR and a version bump; an addition that keeps every existing file valid (a new optional field, a new enum value such as `smart`, ADR-0011) is an ADR without a bump. The model register's new binding is breaking: `governance/models.yaml` becomes version 2 (ADR-0009). | Amends REQ-STA-004 | REQ-STA-004, ADR-0009, ADR-0011, SDD §12 |
| D-46 | Freeze record F-002 supersedes F-001 over the same files, with D-41…D-45 applied. | — | `spec-freeze.json` |

## Decisions for M04 (2026-12-13; D-47…D-54)

The owner's decisions on PR #12 (D-47), answers of 2026-12-13 at the start of M04 (D-48…D-51), and answers given
during M03 that this freeze logs (D-53). D-52 records how the author reads the frozen carried design where
sdlc-harness `21adf8c` has no code for an M04 concern. Details the author added are marked *author's reading*; the
owner can change them.

| ID | Decision | Supersedes or excepts | Binds |
|----|----------|-----------------------|-------|
| D-47 | Three fixes from a security review of the carried `code-intel`, each test-first, are accepted departures from sdlc-harness `21adf8c`: graph files reached through a dangling link are refused; a `[bracketed]` SQL identifier is bounded to one line of 128 characters; git on a scanned repository runs with `GIT_NO_LAZY_FETCH=1` and an empty `GIT_ALLOW_PROTOCOL`. `model-tasks` coverage is gated at 85%, as `code-intel`'s is. The carried `adversarial.test.ts` case "20k same-name functions…" times one run against 15 s, not 5 s: under coverage it takes 5.7–9.3 s on GitHub's ubuntu-24.04 runner. | Excepts SDD §16's "copy" and D-43 | SDD §16, `mcp/`, REQ-SEC-006, REQ-RE-002, REQ-RE-010, REQ-MDL-006 |
| D-48 | `.harness/config.yaml` and evidence keep the carried enforcement values `github` (branch protection enforces the gates) and `harness-fallback` (the harness enforces them); SDD §10's and ADR-0004's "harness mode" is `harness-fallback`. The carried schemas are unchanged (REQ-STA-004). | Corrects SDD §10's values | SDD §10, ADR-0004, REQ-APR-005 |
| D-49 | `sdlc init` picks the mode from branch protection alone: protected is `github`; unprotected and private is `harness-fallback` in lite and smart, and refused in regulated; unprotected and public is refused in every profile. *Author's reading:* protection is read on the integration branch, or the default branch while there is none; protection that cannot be read counts as none (CLAUDE.md rule 21). A `github` repository whose `prod` environment has no required reviewers gets its production approval as `harness-fallback` does: the prod job's first step runs `gate verify` for `prod-release-approval`, which needs a listed release approver's approving review on the release PR (not the requester's in regulated); `init` reports it. | Excepts sdlc-harness's `github detect`, which chose `github` only where the GitHub plan offered both branch protection and environment reviewers, and carried SH-10 §8 and SH-02 §6 step 6 for that case | SDD §10, REQ-APR-005, REQ-APR-001, ADR-0004 |
| D-50 | Until M07, the `sdlc` command reaches GitHub with the person's own `gh` login, for the commands of D-51. `sdlc_state` takes GitHub through an interface and never runs `gh` or reads a credential; tests use a fake. *Author's reading:* `sdlc_state` commits state and the CLI pushes those commits with the person's own git login. No credential enters a run sandbox (CLAUDE.md rule 20). From M07 the CLI is an API client (SDD §6.4) and the worker and API hold GitHub credentials (SDD §10.1). | Excepts SDD §6.4 and §10.1 until M07 | SDD §6.4, §10.1, ADR-0006, plan M04 |
| D-51 | In M04 the state operations are `sdlc_state` functions, and the ported cases test them. The `sdlc` command exposes `init`, `plan status`, `plan validate`, `plan md`, `plan reopen`, `plan abandon`, `gate verify` and `audit verify`; `plan md`, which writes and commits `plan.md`, is in it by the owner's choice. The agent operations become typed tools over the same functions in M06 (SDD §7); `plan md` is also the `plan_md` typed tool. | — | SDD §7, command map, plan M04 |
| D-52 | Where `21adf8c` has no code, M04 builds from the frozen carried design with new tests: the `plan abandon` command (carried SH-02 §6, sdlc-harness's D-58; its `abandonChange` helper, which undoes a failed `plan create`, is ported with its cases), and run records, written by `plan complete`, `plan release` and the next `plan claim` after a lease expires (carried SH-02 §2), with the start fields SDD §8 adds written at claim. Also *author's reading:* a gate whose check comes from a later milestone fails `gate verify` until that check is ported (CLAUDE.md rule 21); the memory audit log is written to `.harness/audit/memory/` on the state branch with git plumbing, so the carried ignore rule for `.harness/audit/` on working trees does not apply to it. | — | SDD §8, carried SH-02 §2 and §6, plan M04 |
| D-53 | Owner answers during M03, logged here. `governance/models.yaml` version 2 keeps version 1's `bindings` object with only `strands: {route}`, the route one of SDD §12's five; `defaults` and `governance` are as in version 1 (2026-12-11). `governance/build-hosts.yaml` is `version: 1` with `hosts` keyed by name, each with `address` (a host name), an optional `port` (default 22) and `hostKey` (a pinned OpenSSH public key line); the admin login and key stay with the worker (2026-12-11). The gate catalogue is the agent schema's 23 gate IDs, `required_gates(profile)` read from `definitions/profiles`, and the extra names `gate verify` takes (`chain`, `recipe`, `branching`); per-gate behaviour stays with `gate verify` (2026-12-12). Skills load from `definitions/skills/<name>/SKILL.md` with frontmatter whose `name` equals the folder and whose `description` is not empty, and every skill an agent names exists; there is no skill schema (2026-12-12). | Completes D-41, D-45 | SDD §5, §6.5, §12, ADR-0009 |
| D-54 | Freeze record F-003 supersedes F-002 over the same files, with D-47…D-53 applied. | — | `spec-freeze.json` |

## Proposals from the spec author (decided at the M00 review, see D-12, D-13)

| ID | Proposal | Why | Status |
|----|----------|-----|--------|
| P-01 | Every plan node runs as its own run: a fresh Strands harness agent in its own session and sandbox. The orchestrator dispatches nodes through typed tools; it does not host specialists in its own process (`as_tool()`). | Matches sdlc-harness node isolation and fresh-context review; the Python docs do not confirm that interrupts propagate through agents used as tools. | Accepted (D-12) |
| P-02 | Git writes, GitHub, Jira and change-state operations are typed tools that the worker executes outside the sandbox; agents never run `git commit`, `git push`, `gh` or a state-changing `sdlc` command through the shell (only the analysis commands the command map allows). | Credentials stay out of the sandbox; policy reads typed arguments instead of parsing shell lines. | Accepted (D-12) |
| P-03 | Strands harness defaults overridden: long-term memory off, the built-in generalist subagent off, the programmatic tool caller off, background tasks off, `web_search` off, `web_fetch` only through the egress proxy, the harness's own `interventions` unset. | Memory is unreviewed state across changes; the generalist is an unnamed agent; the programmatic tool caller isolates code but not the tools it calls. | Rejected: D-13 keeps the defaults on |
| P-04 | Python import packages `sdlc_*` and the CLI command `sdlc` (the repository name is D-11). | Avoids a clash with the `harness` CLI while both exist. | Accepted (D-12) |
| P-05 | Branch protection and CODEOWNERS are required on every onboarded repository, in every profile; sdlc-harness's fallback for repositories without them is withdrawn, and so is the lite rule that a PR author's "Approved" comment counts. | Agents author PRs as the squad App, so the author rule would let an agent approve itself; D-05 needs GitHub to enforce approvals. Depends on Q-09. | Accepted (D-12), amended by D-21 for private repositories |
| P-06 | Container work (the delivery check, tests that need containers) runs in a separate delivery sandbox per check, isolated by a user-space kernel, a microVM or a separate host, never in the run sandbox; if no option meets the isolation bar, the check runs only in the product's own CI. | Keeps the Docker socket out of every run sandbox while keeping sdlc-harness's delivery check (its REQ-AGT-014), which ran on a person's host. | Accepted (D-12) |
| P-07 | In v1 the GitHub Actions entry point runs on a self-hosted runner beside the Compose stack and calls the API with the Actions OIDC token. | GitHub-hosted runners cannot reach a local stack; the OIDC token avoids a stored secret. | Accepted (D-12) |

## Open questions

None. Q-01…Q-09 are answered by D-11 and D-14…D-21; the follow-ups on Q-04, Q-08 and Q-09 and the memory scope were
answered in chat on 2026-12-11 and are part of D-16, D-20, D-21 and D-22; how smart's gates relate to lite's is D-23.
