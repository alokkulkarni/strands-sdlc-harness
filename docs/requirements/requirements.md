---
title: Requirements — strands-sdlc-harness
status: Draft v0.1 — not frozen (freeze in M00)
source: owner decisions D-01…D-10 (clarifications-log.md); sdlc-harness requirements at commit 21adf8c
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
| `maintainer` | the squad's harness owners | everything an approver can; propose changes to agents, skills, MCP grants and permissions (as PRs) |
| `platform-admin` | the platform team | everything; propose model register and MCP registry changes; approve them on GitHub when they did not request them |

Approvals of record (spec freeze, PR merge, release) are not console roles: they are GitHub reviews by the
people branch protection and CODEOWNERS name (D-05).

## 3. Conventions

- **M** must, **S** should, **C** could. IDs are stable; a removed requirement keeps its ID with status
  `withdrawn`.
- Requirements carried from sdlc-harness keep their sdlc-harness text and acceptance, adapted only where
  `carry-over.md` says so. Their new IDs are listed there; this file holds the new and the changed families.
- "Run" means one execution of one plan node by one agent (P-01). "Change" means one change ID and its
  branches, as in sdlc-harness.

## 4. Functional requirements

### 4.1 Strands runtime (RUN)

| ID | Pri | Requirement | Acceptance |
|----|-----|-------------|------------|
| REQ-RUN-001 | M | Agents run on the Strands Python harness, pinned to an exact version. Only the `sdlc_runtime` package imports `strands`. | Import-linter rule fails the build when another package imports `strands`; the lock file pins one version. |
| REQ-RUN-002 | M | Each run builds its agent with the harness factory from the node's agent definition at a recorded definitions commit: instructions from the definition body, the tools its definition allows, its skills, its MCP servers and its model alias. | A run record names the definitions commit, agent ID, model alias and resolved model, Strands version and policy bundle hash; a golden test covers the built configuration for every agent. |
| REQ-RUN-003 | M | Harness defaults are fixed by the runtime, not by the agent: long-term memory off; built-in generalist subagent off; programmatic tool caller off; `web_search` off; `web_fetch` only through the egress proxy; session files on the run volume, outside every repository. | A test builds each agent and asserts these settings; a definition cannot turn them on. |
| REQ-RUN-004 | M | Every run's shell and file tools execute in its own container started from the runner image; the worker creates the container before the run and removes it after. | No shell or file operation reaches the worker host (test with a host canary file); the container is gone after the run, whatever its outcome. |
| REQ-RUN-005 | S | Nodes that need macOS (Swift, iOS builds) run their shell and file tools on a registered macOS build host over SSH. | A Swift fixture node builds on the host; the host is listed in `governance/build-hosts.yaml`. Depends on Q-05. |
| REQ-RUN-006 | M | Every model call goes through the central gateway using the agent's model alias, carrying the trace context and the spend tags (change, node, agent, squad). | Gateway logs show each tag and the trace ID for every call of a smoke run; a direct provider endpoint is unreachable from the worker. |
| REQ-RUN-007 | M | Git, GitHub, Jira and gate operations are typed tools that the worker executes outside the sandbox. GitHub, Jira and gateway credentials never enter the sandbox. | The sandbox environment and filesystem contain no credential (test scans both); `git push`, `gh` and `sdlc` through the shell are denied by policy. |
| REQ-RUN-008 | M | The orchestrator dispatches plan nodes through typed tools; every node runs as its own run with a fresh agent, its own session and its own sandbox, in the node's worktree. | A critic run never sees the author run's conversation (test on the session store); a writer node's commits land only on its node branch. |
| REQ-RUN-009 | M | Runs resume: change state is read from `.harness/` files and the conversation from the run's Strands session snapshot; a worker restart resumes a paused or interrupted run by its session ID. | Kill the worker mid-run and while a run waits on an approval; both resume and finish with one audit chain. |
| REQ-RUN-010 | M | Run events (model output, tool calls, policy decisions, interrupts, node status, spend) stream to the console as they happen. | Events reach the console within 2 s of the worker emitting them (p95, local Compose). |
| REQ-RUN-011 | M | A run can be started from the console, from the `sdlc` CLI, or by a GitHub Actions workflow (label or comment), always under the squad's service identity for the agent's own actions. | The three entry points start the same smoke node; commits and PRs carry the squad GitHub App identity. |
| REQ-RUN-012 | S | Independent ready nodes run in parallel, up to the squad's roster limits and the worker's run slots. | A plan with three independent nodes runs them at once with slots ≥ 3; never more than the roster allows. |
| REQ-RUN-013 | M | A run stops at its budget: per run, per plan (carried REQ-ORC-011) and per squad at the gateway. | A run over budget ends `paused-budget` with state saved; resuming needs a raised budget in the plan. |

### 4.2 Policy and permissions (POL)

| ID | Pri | Requirement | Acceptance |
|----|-----|-------------|------------|
| REQ-POL-001 | M | One policy plugin is attached to every agent of every run. It decides every tool call before it runs and cancels a denied call with the reason the agent sees. | Every tool of every agent passes through it (test enumerates the built tools); a denied call never executes. |
| REQ-POL-002 | M | Static permissions — per agent: tools, shell command prefixes, writable paths, MCP servers and tools, network destinations — are compiled from `definitions/` and `governance/` into a policy bundle (Cedar). Default deny. | Golden tests for the compiled bundle; an agent without a grant is denied; the bundle hash is in every run record. |
| REQ-POL-003 | M | The stateful rules of sdlc-harness's hooks carry over with their test cases: protected and state branches, spec integrity, secret patterns in writes, cost guard, no direct merge, no agent approval, checkout scope, MCP scope per squad, verdict and gate recording only by the agent whose gates produce them. | Each ported rule passes its sdlc-harness cases translated to Strands tool calls (parity table in the PR). |
| REQ-POL-004 | M | Stop rules: the orchestrator cannot finish while a dispatched node is neither complete nor escalated, and a reviewer cannot finish without recording its verdict. The runtime re-prompts the agent a bounded number of times, then ends the run `blocked`; `sdlc gate verify` stays the control. | Tests for each rule: a re-prompt, then `blocked` at the bound; a run that recorded its verdict ends normally. |
| REQ-POL-005 | M | Tool calls that need a person (by registry risk class, profile and agent grant) pause the run with an interrupt; the run resumes when an `approver` approves or denies it in the console, with a reason. | A `risk: write` MCP call in the regulated profile pauses; approve and deny both resume; the decision is in the audit chain. |
| REQ-POL-006 | M | Policy fails closed: an error, a missing bundle or a decision over its time budget denies. | Fault-injection tests for each case. |
| REQ-POL-007 | M | Every decision — allow, deny, interrupt, approval, denial by a person, re-prompt — is written to the run's hash-chained audit record with the rule or person that decided it. | A tampered chain fails `sdlc audit verify`; every decision type appears in a smoke run's chain. |
| REQ-POL-008 | M | Permissions change only through a reviewed PR on this repository. In the regulated profile the approver is not the requester. | The console permission editor produces a PR, never a direct change; CI recompiles the bundle and runs the affected agents' evals. |

### 4.3 State (STA)

| ID | Pri | Requirement | Acceptance |
|----|-----|-------------|------------|
| REQ-STA-001 | M | Change state — clarifications, freeze records, plan DAG, claims, verdicts, gates, evidence, run records, audit — stays in schema-validated files under `.harness/` on the change's branches and the state branch, as in sdlc-harness (carried ADR-0003). | Deleting the API's cache loses nothing: the console rebuilds every view from git. |
| REQ-STA-002 | M | Run-local state — Strands session snapshots, pending interrupts, offloaded tool results — lives on the run volume. It is never read by a gate and is deleted after the retention period (Q-04). | Gates pass and fail identically with the run volume removed; a retention job deletes expired run state. |
| REQ-STA-003 | M | Writes to change state go only through the state library (`sdlc_state`), as commits by the identity the requirement names; the API and the console never edit `.harness/` files directly. | Import rule and tests; a console answer to a clarification is a commit by the person. |
| REQ-STA-004 | M | Every schema carried from sdlc-harness keeps its meaning; a change to a schema is an ADR and a version bump. | Pydantic models validate every sdlc-harness fixture's `.harness/` files. |

### 4.4 Approvals (APR)

| ID | Pri | Requirement | Acceptance |
|----|-----|-------------|------------|
| REQ-APR-001 | M | The approvals of record are GitHub reviews and environment approvals: spec freeze (review on the spec phase PR), node, phase and change PRs, and production release. Branch protection and CODEOWNERS enforce them. | A change cannot merge without them even when the harness is bypassed (test against a fixture repo with protection on). |
| REQ-APR-002 | M | The console shows pending and given approvals with links to GitHub. A console action is never recorded as a gate approval. | No API endpoint writes a human gate; the inbox links each item to its review. |
| REQ-APR-003 | M | Agents act under the squad's GitHub App identity; people approve under their own. Agents can never write a review. | `deny-agent-approval` parity cases pass; branch protection requires CODEOWNER reviews by people. |
| REQ-APR-004 | M | In the regulated profile, the person who approves a paused tool call is not the person who started the run. | Test: the requester's approval is refused. |

### 4.5 Console (CON)

| ID | Pri | Requirement | Acceptance |
|----|-----|-------------|------------|
| REQ-CON-001 | M | Sign-in by OIDC; the roles in §2 come from identity-provider groups; every API call is authorised by role. | Role matrix tests for every endpoint; Dex in the local stack. |
| REQ-CON-002 | M | Changes view: each change's phase, plan DAG, nodes and their status, gates, PRs, spend and blockers, read from `.harness/` state. | Matches `sdlc plan status --json` for every fixture plan. |
| REQ-CON-003 | M | Run view: the live stream of a run (REQ-RUN-010) and the replay of a finished run from its records. | Smoke run watched live and replayed; same events in both. |
| REQ-CON-004 | M | Start and steer work: onboard a repository (detect, then an onboarding PR), start a change from a request or a Jira feature, resume, pause and stop runs. | Each action from the console produces the same state as the `sdlc` CLI command it wraps. |
| REQ-CON-005 | M | Clarifications: the requester answers Phase 0 questions in the console; each answer is committed under the person's own GitHub identity. | The commit author is the person; an agent cannot answer (carried rule). |
| REQ-CON-006 | M | Approvals inbox: paused tool calls to approve or deny (REQ-POL-005) and the GitHub reviews waiting on the signed-in person. | Inbox counts match GitHub and the paused runs. |
| REQ-CON-007 | M | Registry views and editors: agents (subagents), skills, MCP servers and grants, model aliases, permissions and profiles. An edit is validated, previewed as a diff, then opened as a PR on this repository. | Each editor opens a PR whose CI validates it; nothing is live before merge. |
| REQ-CON-008 | M | Skill authoring: create or edit a `SKILL.md` (front matter and instructions, agentskills.io format) with lint, and attach it to agents. | A new skill PR passes lint and is loaded by the agents it is attached to after merge. |
| REQ-CON-009 | M | Subagent authoring: create or edit an agent definition (role, instructions, model alias, tools, skills, MCP servers, gates, modes) with schema validation; a new agent's PR must add its minimum eval cases (carried REQ-QA-008). | Schema and eval-stub checks fail a PR that lacks them. |
| REQ-CON-010 | S | Trace view of a change (carried REQ-OBS-004) and squad status (carried REQ-SQD-009). | Same content as `sdlc audit trace --json`. |
| REQ-CON-011 | M | The console meets WCAG 2.2 AA. | Automated axe checks in Playwright and a manual keyboard pass per page. |

## 5. Non-functional requirements

Carried NFR-001…011 apply as adapted in `carry-over.md`. New:

| ID | Area | Requirement |
|----|------|-------------|
| NFR-012 | Dependency risk | Strands is pinned exactly; an upgrade is a PR with the full eval suite green and the policy parity tests green (ADR-0001). |
| NFR-013 | Availability | A worker or API restart loses no change state and no pending approval (REQ-RUN-009, REQ-STA-001). |
| NFR-014 | Latency | Console views load in under 2 s (p95) for a change with 100 nodes on the local stack. |
| NFR-015 | Isolation | One run cannot read another run's sandbox, session or worktree. |

## 6. Out of scope for v1

- Claude Code, GitHub Copilot and any IDE surface (D-01); the plugin marketplace and generated platform files.
- More than one squad (D-08); multi-repository changes (Q-07).
- iOS work unless a macOS build host is available (Q-05).
- A database for change state (D-04).
- The managed AgentCore harness as a runtime target (revisit after M15).

## 7. Traceability

Requirements → milestones: `plan/build-plan.md` §3. Requirements → design: each SDD section names the
requirements it meets. Carried requirements: `carry-over.md`.
