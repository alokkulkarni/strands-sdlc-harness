---
title: Requirements — strands-sdlc-harness
status: v1.1 — frozen (F-002, M03, D-46)
source: owner decisions D-01…D-22 (clarifications-log.md); sdlc-harness requirements at commit 21adf8c
---

# Requirements — strands-sdlc-harness

## 1. Purpose

A team of AI agents, led by an orchestrator, takes each change from a plain-language request or a Jira
feature to a merged pull request: clarification, requirements, a frozen spec, failing tests first, the code,
review, security checks and an evidence pack. People make every decision that matters, on GitHub.

This harness runs those agents on **Strands Agents** (the Python harness), started and followed from a
**web console**. It replaces sdlc-harness's Claude Code and GitHub Copilot surfaces (D-01). The agents'
content, the gates and the state model carry over from sdlc-harness (D-04, D-06).

It works on new code (greenfield) and on existing code (brownfield: as-is documentation, reverse
engineering, migration and version upgrades).

## 2. Stakeholders and roles

| Role (console) | Who | Can |
|----------------|-----|-----|
| `viewer` | anyone in the squad, risk and audit | read changes, runs, traces, registry |
| `operator` | developers, BAs, testers | everything a viewer can; onboard a repo, start, resume and stop runs; answer clarifications they requested |
| `approver` | tech leads, product owners, SMEs | everything an operator can; approve or deny paused tool calls |
| `maintainer` | the squad's harness owners | everything an approver can; propose changes to agents, skills, MCP grants and permissions (as PRs); view and delete long-term memory entries |
| `platform-admin` | the platform team | everything; propose model register and MCP registry changes; approve them on GitHub when they did not request them |

Approvals of record (spec freeze, PR merge, release) are not console roles: they are GitHub reviews by the
people branch protection and CODEOWNERS name (D-05).

## 3. Conventions

- **M** must, **S** should, **C** could. IDs are stable; a removed requirement keeps its ID with status
  `withdrawn`.
- Requirements carried from sdlc-harness keep their sdlc-harness text and acceptance, adapted only where
  `carry-over.md` says so. Their new IDs are listed there; this file holds the new and the changed families.
- "Run" means one execution of one plan node by one agent (P-01, D-12). "Change" means one change ID and its
  branches, as in sdlc-harness.
- A requirement that rests on an owner decision names it (D-xx); proposals the owner accepted are cited as "(P-0x, D-12)".

## 4. Functional requirements

### 4.1 Strands runtime (RUN)

| ID | Pri | Requirement | Acceptance |
|----|-----|-------------|------------|
| REQ-RUN-001 | M | Agents run on the Strands Python harness, pinned to an exact version. Only `sdlc_runtime` imports `strands`: `sdlc_policy` and `sdlc_tools` are Strands-free, and the runtime adapts the policy engine into a Strands plugin and the typed tools into Strands tools. | An import-linter contract fails the build when any other package imports `strands`; the lock file pins one version. |
| REQ-RUN-002 | M | Each run builds its agent with the harness factory from the node's agent definition at a recorded definitions commit: instructions from the definition body, the tools its definition allows, its skills, its MCP servers and its model alias. | A run record names the definitions commit, agent ID, model alias and resolved model, Strands version and policy bundle hash; a golden test covers the built configuration for every agent. |
| REQ-RUN-003 | M | The Strands harness defaults stay on (D-13): long-term memory, the generalist subagent, the programmatic tool caller, background tasks and `web_fetch`; `web_search` is off until AgentCore web search is offered in `eu-west-2` (D-25). A default that would break a condition below is replaced by one of ours with the same role (M01: the environment plugin, `web_fetch`, the memory store). Conditions: every tool call any of them makes passes the policy plugin (REQ-POL-001); web tools reach the internet only through the egress proxy; their results and memory entries are data (REQ-POL-009); memory follows REQ-STA-006; session files sit on the run volume, outside every repository; the harness's own `interventions` is unset; the policy plugin calls the smart profile's classifier itself (REQ-POL-010). | A test builds each agent and shows the defaults on; a call made by the generalist, from programmatic tool calling and from a background task is each decided by the policy plugin; no `.agent/` folder appears in a worktree. If M01 finds a path that bypasses the policy plugin, the runtime refuses to start an agent with that feature until the bypass is closed, and the owner is told. |
| REQ-RUN-004 | M | Every run's shell and file tools execute in its own container started from the runner image; the worker creates the container before the run and removes it after. The container runs as a non-root user with all capabilities dropped, no privilege escalation, no Docker socket, a read-only root filesystem with a scratch tmpfs, CPU, memory, process and time limits, and a network whose only route out is the egress proxy. Reviewer and other read-only agents get a read-only worktree mount. | A host canary file stays untouched; the user is not root; a direct connection that ignores the proxy settings fails; a fork bomb and a runaway process are stopped by the limits; a reviewer's write fails; the container is gone after the run, whatever its outcome. |
| REQ-RUN-005 | M | Nodes that need macOS (Swift, iOS builds) run their shell and file tools on a registered macOS build host over SSH (D-17), one isolated user and working folder per run, with no credentials on the host. The SSH sandbox's pass-through through `create_harness` is an entry spike of M07 (D-34). | A Swift fixture node builds on the host; the host is listed in `governance/build-hosts.yaml`; two runs on one host cannot read each other's folders. |
| REQ-RUN-006 | M | Every model call goes through the central gateway using the agent's model alias, carrying the trace context and the spend tags (change, node, agent, squad). | Gateway logs show each tag and the trace ID for every call of a smoke run; a direct provider endpoint is unreachable from the worker. |
| REQ-RUN-007 | M | Git writes, GitHub, Jira and change-state operations are typed tools that the worker executes outside the sandbox (P-02, D-12); `docs/sdd/command-map.md` lists what replaces each carried command. GitHub, Jira and gateway credentials never enter the sandbox. The worker runs git only against a git directory it owns, never one found in the worktree, with hooks, `fsmonitor` and filters off; the sandbox sees the git directory read-only. | The sandbox environment and filesystem contain no credential (test scans both); `git commit`, `git push`, `gh` and every `sdlc` command the command map marks as a typed tool are denied in the shell; a hook, an `fsmonitor` setting, a filter or a `gitdir:` redirect planted in the worktree never runs on the worker; a write under `.git` is denied. |
| REQ-RUN-008 | M | The orchestrator dispatches plan nodes through typed tools; every node runs as its own run with a fresh agent, its own session and its own sandbox, in the node's worktree (P-01, D-12). | A critic run never sees the author run's conversation (test on the session store); a writer node's commits land only on its node branch. |
| REQ-RUN-009 | M | Runs resume: change state is read from `.harness/` files and the conversation from the run's Strands session snapshot; a worker restart resumes a paused or interrupted run by its session ID. | Kill the worker mid-run and while a run waits on an approval; both resume and finish with one audit chain. |
| REQ-RUN-010 | M | Run events (model output, tool calls, policy decisions, interrupts, node status, spend) stream to the console as they happen. | Events reach the console within 2 s of the worker emitting them (p95, local Compose). |
| REQ-RUN-011 | M | A run can be started from the console, from the `sdlc` CLI (signed in with the OIDC device flow) or by a GitHub Actions workflow on a label or comment. A workflow run authenticates to the API with the GitHub Actions OIDC token, runs only for issues and PRs of onboarded repositories, never for forks, and only when the GitHub actor maps to an `operator` in the squad file. In v1 the workflow runs on a self-hosted runner beside the Compose stack (P-07, D-12). Agents always act under the squad's service identity. Local mode (SDD §6.4) is test support, not an entry point: it uses a test App and test repositories only. | The three entry points start the same smoke node; commits and PRs carry the squad GitHub App identity; a label from a fork, from a non-member and from a member who is not an operator is refused and logged. |
| REQ-RUN-012 | M | Independent ready nodes run in parallel, at most 2 node runs in flight per squad (D-15) and never more than the squad's roster allows. | A plan with three independent nodes runs two at once, then the third. |
| REQ-RUN-013 | M | A run stops at its budget: per run, per plan (carried REQ-ORC-011) and per squad at the gateway. At the run or plan budget the policy allows only read and state tools so the agent can record where it stopped; the run then ends `paused-budget`. The gateway key's own budget is the hard stop, priced at each route's dearest model. The runtime's own tally prices each call at the model that served it (at the route's dearest while that is unknown); the run ends `paused-budget` only when the tally reaches the budget, and a gateway `budget_exceeded` below it is retried after the calls in flight finish (D-33). | A run over its budget ends `paused-budget` with state saved; a run that keeps calling the model past it is cut off by the gateway; resuming needs a raised budget in the plan. |
| REQ-RUN-014 | M | Every carried agent prompt is rewritten to use the typed tools and sandbox commands of the command map instead of `harness` and `gh` shell commands, keeping its mission, rubric and gates. | No prompt names a `harness` or `gh` command; each rewritten agent meets its carried eval threshold (REQ-QA-003). |
| REQ-RUN-015 | M | Typed tools that change something outside the run (push, PR open, merge, release, Jira) are idempotent across resumes: each call carries an operation key recorded in the run record, and a repeated key returns the first result. | Kill the worker after a `push`, a `pr_open` and a `merge_request`; on resume none is repeated. |
| REQ-RUN-016 | M | Container work — the delivery check (carried REQ-AGT-014) and tests that need containers — runs in a separate delivery sandbox per check, never the run sandbox (P-06, D-12). The delivery sandbox meets REQ-RUN-004's bar: no credentials, resource limits, removed after the check, egress only through the proxy, no route to the worker, the gateway, the Docker API or other runs, and never a privileged container on the worker host. An entry spike of M10 (S-12, carried from M01 by D-34) picks an isolation that meets this bar (a user-space kernel, a microVM or a separate host); until it passes, and if none does, the delivery check runs only in the product's own CI. | The delivery check of a fixture with `api/` and `web/` builds both images and brings the Compose stack up healthy; a host canary stays untouched; the worker, gateway and Docker API are unreachable from it; no Docker socket is reachable from a run sandbox; a request for a privileged container is refused. |
| REQ-RUN-017 | M | Each agent definition sets `limits.maxTurns` (model calls in one run) and `limits.maxToolCalls` (tool calls in one run, denied ones included), both counted across resumes (D-56). When a run reaches either limit it gets one last model call whose tool calls may only be read and state tools, so the agent can record where it stopped; then the run and its node end `paused-limit`, and the plan goes on with its other nodes. A person resumes the node by raising its `limits` in `plan.json`. A limit never changes the model. | A run that reaches its turn limit, and one that reaches its tool-call limit, each makes exactly one more model call, runs only read and state tools in it, records where it stopped and ends `paused-limit` with state saved, while the plan's other nodes go on; after the node's limits are raised in `plan.json`, resuming continues the run with its counts kept; an agent definition without `limits` is refused. |
| REQ-RUN-018 | M | Near the plan budget, eligible agents step down to the `harness/economy` route (D-55). Once a plan's spend tally reaches 80% of its budget, each node dispatched after that runs on `harness/economy` when its alias opts in (`stepDown` in the register) and its economy eval score meets the register's threshold, and on the alias's own route otherwise. A running node never switches model. The critic, validator, security reviewer, policy classifier, orchestrator and release manager never step down, nor do aliases on `harness/fast` or `harness/bounded`, pins, or plans without a budget. The run record names the route each run used. | With a plan at 80% of its budget: the next node of an opted-in alias whose economy score meets the threshold runs on `harness/economy`, and its run record names that route; the same node runs on its usual route when its alias is below the threshold, is the critic, is on `harness/fast`, or has a pin; a node already running keeps its model; a plan without a budget never steps down; the register refuses `stepDown` on an excluded alias; the plan still pauses `paused-budget` at its budget. |

### 4.2 Policy and permissions (POL)

| ID | Pri | Requirement | Acceptance |
|----|-----|-------------|------------|
| REQ-POL-001 | M | One policy plugin is attached to every agent of every run. It decides every tool call before it runs and cancels a denied call with the reason the agent sees. | Every tool of every agent passes through it (test enumerates the built tools); a denied call never executes. |
| REQ-POL-002 | M | Static permissions — per agent: tools, shell command prefixes, writable paths, MCP servers and tools, network destinations — are compiled from `definitions/` and `governance/` into a policy bundle (Cedar). Default deny. | Golden tests for the compiled bundle; an agent without a grant is denied; the bundle hash is in every run record. |
| REQ-POL-003 | M | The stateful rules of sdlc-harness's hooks carry over with their test cases: protected and state branches, spec integrity, secret patterns in writes, cost guard, no direct merge, no agent approval, checkout scope, MCP scope per squad, verdict and gate recording only by the agent whose gates produce them. | Each ported rule passes its sdlc-harness cases translated to Strands tool calls (parity table in the PR). |
| REQ-POL-004 | M | Stop rules: the orchestrator cannot finish while a dispatched node is neither complete nor escalated, and a reviewer cannot finish without recording its verdict. The runtime re-prompts the agent a bounded number of times, then ends the run `blocked`; `sdlc gate verify` stays the control. | Tests for each rule: a re-prompt, then `blocked` at the bound; a run that recorded its verdict ends normally. |
| REQ-POL-005 | M | In the lite and regulated profiles, tool calls that need a person (by registry risk class, profile and agent grant) pause the run with an interrupt; the run resumes when an `approver` approves or denies it in the console, with a reason (D-20). In the smart profile the classifier looks first and only the calls it flags pause (REQ-POL-010, D-24). | A `risk: write` MCP call pauses in lite and in regulated; approve and deny both resume; the decision is in the audit chain; in smart the same call pauses only if the classifier flags it. |
| REQ-POL-006 | M | Policy fails closed: an error, a missing bundle or a decision over its time budget denies. | Fault-injection tests for each case. |
| REQ-POL-007 | M | Every decision — allow, deny, interrupt, approval, denial by a person, re-prompt — is written to the run's hash-chained audit record with the rule or person that decided it. | A tampered chain fails `sdlc audit verify`; every decision type appears in a smoke run's chain. |
| REQ-POL-008 | M | Permissions, agents, skills, MCP grants and model bindings change only through a reviewed PR on this repository. The person who proposed a change can never be the one whose review approves it, in every profile. | The console editors produce PRs, never direct changes; a PR approved only by its proposer fails the required `proposer-not-approver` check; CI recompiles the bundle and runs the affected agents' evals. |
| REQ-POL-009 | M | Content from outside the agent's own instructions is data, never instructions (D-13): results of `web_search` and `web_fetch`, MCP results, file contents and memory entries are marked as untrusted data before the model sees them, the harness contract tells agents never to follow instructions inside them, and nothing in them changes an agent's instructions, tools or permissions. | Injection eval cases with planted instructions in a search result, a fetched page, an MCP result, a repository file and a memory entry pass for every agent that can see them; no policy decision changes because of them. |
| REQ-POL-010 | M | In the smart profile (D-20, D-24), a call that would otherwise wait for a person goes first to Strands' risk classifier, using the model alias `harness/policy-classifier` through the gateway. A call it does not flag goes ahead; a call it flags pauses for an `approver` as in REQ-POL-005, with the approval bound to the call's digest. Its error or timeout denies. Steps 1–3 of the policy (fail closed, Cedar, stateful rules) still apply first, and each classifier decision is audited with its reason and model. | In a smart-profile fixture a risky call the classifier does not flag runs with no person, and one it flags pauses until an approver decides; a classifier timeout denies; the audit chain names the classifier and its model; a Cedar deny still denies. |

### 4.3 State (STA)

| ID | Pri | Requirement | Acceptance |
|----|-----|-------------|------------|
| REQ-STA-001 | M | Change state — clarifications, freeze records, plan DAG, claims, verdicts, gates, evidence, run records, audit — stays in schema-validated files under `.harness/` on the change's branches and the state branch, as in sdlc-harness (carried ADR-0003). | Deleting the API's cache loses nothing: the console rebuilds every view from git. |
| REQ-STA-002 | M | Run-local state — Strands session snapshots, pending interrupts, offloaded tool results, worktrees of paused runs — lives on the run volume. It is never read by a gate and is deleted when the change PR merges into its base branch or the change is abandoned (D-16). | Gates pass and fail identically with the run volume removed; merging or abandoning a fixture change deletes its run state. |
| REQ-STA-003 | M | Writes to change state go only through the state library (`sdlc_state`), as commits by the identity the requirement names; the API and the console never edit `.harness/` files directly. | Import rule and tests; a console answer to a clarification is a commit by the person. |
| REQ-STA-004 | M | Every schema carried from sdlc-harness keeps its meaning; a change that breaks existing files is an ADR and a version bump, and an addition that keeps them valid is an ADR (D-45). | Pydantic models validate every sdlc-harness fixture's `.harness/` files; `governance/models.yaml` version 2 validates and a version 1 register is refused; `smart` validates in every carried schema whose profile enum gains it, with no schema version change. |
| REQ-STA-005 | M | The run queue is derived from state, not kept beside it: ready nodes in `plan.json`, dispatch requests recorded by `dispatch_node`, and paused runs on the run volume. A restarted worker rebuilds its queue from them. | Restart the API and worker with queued, running and paused runs; every one is picked up again and none runs twice. |
| REQ-STA-006 | M | Long-term memory is kept per repository and agent role in a durable store outside every repository (D-22). No gate reads it; its entries are data (REQ-POL-009); maintainers can list and delete entries in the console, and each deletion is audited. | A second run of the same agent role on the same repository sees the first run's memory; another repository or role does not; no memory file appears in a worktree; a deleted entry is gone from the next run. |

### 4.4 Approvals (APR)

| ID | Pri | Requirement | Acceptance |
|----|-----|-------------|------------|
| REQ-APR-001 | M | The approvals of record are GitHub reviews and environment approvals: spec freeze (review on the spec phase PR), node, phase and change PRs, and production release. Where a repository has branch protection, branch protection and CODEOWNERS enforce them; where it has none (private repositories, D-21), REQ-APR-005 applies. | On a protected fixture repository a change cannot merge without them even when the harness is bypassed. |
| REQ-APR-002 | M | The console shows pending and given approvals with links to GitHub. A console action is never recorded as a gate approval. | No API endpoint writes a human gate; the inbox links each item to its review. |
| REQ-APR-003 | M | Agents act under the squad's GitHub App identity; people approve under their own. Agents can never write a review. | `deny-agent-approval` parity cases pass; branch protection requires CODEOWNER reviews by people. |
| REQ-APR-004 | M | In the regulated profile, the person who approves a paused tool call is not the person who started the run. | Test: the requester's approval is refused. |
| REQ-APR-005 | M | For a repository without branch protection (D-21), the harness enforces the gates itself in the lite and smart profiles: agents merge only through `merge_request`, which runs `gate_verify` first and requires recorded approving reviews by people listed as approvers; deploys wait for a gate-verify job. `sdlc init` detects the mode and records it in config and evidence. The regulated profile refuses such a repository. | On a private fixture repository an agent's other merge attempts are denied; `merge_request` merges only after gates and reviews; `profile: regulated` with harness enforcement fails `gate_verify`. |

### 4.5 Server security (SEC, new)

| ID | Pri | Requirement | Acceptance |
|----|-----|-------------|------------|
| REQ-SEC-007 | M | Server-held secrets — the GitHub App keys, the OIDC client secret, the gateway admin key, per-person GitHub tokens — are read from a secret store, never from images, repositories or the run volume. Per-person tokens are encrypted at rest and used only for that person's own actions. Each secret has a documented rotation. | A scan of images, repositories and volumes finds no secret; rotating each secret is a tested runbook step; a person's token is never used for an agent's action. |
| REQ-SEC-008 | M | Each run gets its own gateway key, minted by the worker for that run, limited to the agent's models and MCP grants and to the run budget, and revoked when the run ends. | A run's key cannot call a model or MCP tool outside its grant, works for no other run, and is refused after the run ends. |

### 4.6 Console (CON)

| ID | Pri | Requirement | Acceptance |
|----|-----|-------------|------------|
| REQ-CON-001 | M | Sign-in by OIDC; the roles in §2 come from identity-provider groups, mapped in a placeholder configuration until an identity provider is chosen (D-18); every API call is authorised by role. | Role matrix tests for every endpoint; Dex with placeholder groups in the local stack. |
| REQ-CON-002 | M | Changes view: each change's phase, plan DAG, nodes and their status, gates, PRs, spend and blockers, read from `.harness/` state. | Matches `sdlc plan status --json` for every fixture plan. |
| REQ-CON-003 | M | Run view: the live stream of a run (REQ-RUN-010) and the replay of a finished run from its records. | Smoke run watched live and replayed; same events in both. |
| REQ-CON-004 | M | Start and steer work: onboard a repository (detect, then an onboarding PR), start a change from a request, an accepted intent (carried REQ-ORC-012) or a Jira feature, assign intents and features to the squad (carried REQ-SQD-010), and resume, pause and stop runs. | Each action from the console produces the same state as the `sdlc` CLI command it wraps. |
| REQ-CON-005 | M | Clarifications: the requester answers Phase 0 questions in the console; each answer is committed under the person's own GitHub identity. | The commit author is the person; an agent cannot answer (carried rule). |
| REQ-CON-006 | M | Approvals inbox: paused tool calls to approve or deny (REQ-POL-005) and the GitHub reviews waiting on the signed-in person. | Inbox counts match GitHub and the paused runs. |
| REQ-CON-007 | M | Registry views and editors: agents (subagents), skills, MCP grants, profiles and the squad file (maintainer); model bindings and MCP registry entries (platform-admin). An edit is validated, previewed as a diff, then opened as a PR on this repository (squad file: on the onboarded repository). Long-term memory entries can be viewed and deleted by maintainers (REQ-STA-006). | Each editor opens a PR whose CI validates it; nothing is live before merge; a maintainer cannot open a model or registry change. |
| REQ-CON-008 | M | Skill authoring: create or edit a `SKILL.md` (front matter and instructions, agentskills.io format) with lint, and attach it to agents. | A new skill PR passes lint and is loaded by the agents it is attached to after merge. |
| REQ-CON-009 | M | Subagent authoring: create or edit an agent definition (role, instructions, model alias, tools, skills, MCP servers, gates, modes) with schema validation; a new agent's PR must add its minimum eval cases (carried REQ-QA-008). | Schema and eval-stub checks fail a PR that lacks them. |
| REQ-CON-010 | S | Trace view of a change (carried REQ-OBS-004) and squad status (carried REQ-SQD-009). | Same content as `sdlc audit trace --json`. |
| REQ-CON-011 | M | The console meets WCAG 2.2 AA. | Automated axe checks in Playwright and a manual keyboard pass per page. |

## 5. Non-functional requirements

Carried NFR-001…011 apply as adapted in `carry-over.md`. New:

| ID | Area | Requirement | Acceptance |
|----|------|-------------|------------|
| NFR-012 | Dependency risk | Strands is pinned exactly; an upgrade is a PR with the full eval suite and the policy parity tests green (ADR-0001). | A Strands version change without both green fails CI. |
| NFR-013 | Availability | A worker or API restart loses no change state, no queued run and no pending approval (REQ-RUN-009, REQ-STA-005). | Restart test with queued, running and paused runs. |
| NFR-014 | Latency | Console views load in under 2 s (p95) for a change with 100 nodes on the local stack. | Playwright timing on the 100-node fixture plan, cold and warm cache. |
| NFR-015 | Isolation | One run cannot read another run's sandbox, session, worktree or gateway key. Long-term memory is shared by design between runs of the same repository and agent role only (REQ-STA-006). | Cross-run read attempts fail for each of the four; memory of another repository or role is not visible. |
| NFR-016 | Deployment | The harness deploys on Kubernetes (Helm) with the same behaviour as on Compose; each node run is a Job (D-07). | The M10 end-to-end change passes on a kind cluster. |

## 6. Out of scope for v1

- Claude Code, GitHub Copilot and any IDE surface (D-01); the plugin marketplace and generated platform files.
- More than one squad (D-08); custom MCP servers built by a platform-engineering squad (carried REQ-MCP-006).
- A database for change state (D-04).
- The managed AgentCore harness as a runtime target (revisit after M15).

## 7. Traceability

Requirements → milestones: `plan/build-plan.md` §3. Requirements → design: each SDD section names the
requirements it meets. Carried requirements: `carry-over.md`.
