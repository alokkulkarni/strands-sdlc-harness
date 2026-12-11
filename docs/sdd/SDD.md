---
title: Software design document — strands-sdlc-harness
status: Draft v0.1 — not frozen (freeze in M02)
date: 2026-12-11
requirements: docs/requirements/requirements.md, docs/requirements/carry-over.md
---

# Software design document — strands-sdlc-harness

## 1. Scope

This document designs a harness that runs sdlc-harness's agent team on Strands Agents, driven from a web console.
It covers the runtime, policy, state, approvals, console and API, models, sandboxing, deployment and the port from
sdlc-harness. The behaviour of the agents, the phases, the gates, the profiles and the artefact chain is carried
from sdlc-harness unchanged except where `carry-over.md` says otherwise; this document does not restate it. The
carried sdlc-harness SDD sections are in `docs/sdd/carried/` (prefix `SH-`, commit `21adf8c`).

Markers: **(M01)** — depends on a spike question in §17, confirmed or corrected before the M02 freeze.
**(P-0x, proposed)** — rests on a proposal the owner accepts or rejects at the M00 review (clarifications log).

**Strands facts used here** come from the Strands documentation, read on 2026-12-11: the harness overview and
configuration reference (factory options and defaults), the harness pages on interventions, subagents, skills and
sessions, the production page, the SDK pages on hook events, custom plugins, interrupts, sandboxes and the
available sandboxes, and the Dogwood authorization page (all under `strandsagents.com/docs/user-guide/`).

## 2. Decisions at a glance

| Topic | Decision | Record |
|-------|----------|--------|
| Runtime | Strands Python harness, pinned; only `sdlc_runtime` imports it | ADR-0001 |
| Languages | Python backend, TypeScript console; `code-intel` stays a TypeScript MCP server | ADR-0002 |
| State | `.harness/` files in git; run-local state on the run volume; queue derived from state | ADR-0003 |
| Approvals | GitHub reviews of record; the console mirrors them; branch protection required (P-05, proposed) | ADR-0004 |
| Policy | One engine, adapted as one Strands plugin: fail closed → Cedar → stateful rules → people → audit | ADR-0005 |
| Credentials | Typed tools run by the worker; nothing secret in the sandbox (P-02, proposed) | ADR-0006 |
| Isolation | One hardened container per node run; separate delivery sandbox (P-06, proposed) | ADR-0007 |
| Configuration | Definitions loaded at a pinned commit; console edits are PRs | ADR-0008 |
| Models | Aliases through the central gateway; one key per run | ADR-0009 |

## 3. System context

![System context](../architecture/png/a01-system-context.png)

People work in two places: the **console** (start, watch and steer work; answer questions; approve paused tool
calls; propose configuration changes) and **GitHub** (review and approve the pull requests that carry specs,
code and evidence). The harness reaches models and shared MCP servers only through the **gateway**, and Jira
through its MCP server there.

## 4. Containers

![Containers](../architecture/png/a02-containers.png)

| Container | Responsibility | Technology | Requirements |
|-----------|----------------|------------|--------------|
| Console | Changes, runs, approvals inbox, clarifications, registry editors, squad and trace views | TypeScript, React, Vite | REQ-CON-* |
| Control API | OIDC sign-in, role checks, REST and server-sent events, reads state from git, opens configuration PRs, accepts run requests | Python, FastAPI | REQ-CON-*, REQ-STA-003, REQ-RUN-011 |
| Worker | Run slots, per-run containers and keys, worktrees and git, typed tools with the squad's credentials, event stream, resume | Python | REQ-RUN-004, 007, 009–016, REQ-SEC-008 |
| Runtime (`sdlc_runtime`) | Builds each node's Strands harness agent; adapts the policy engine and typed tools to Strands; the only importer of `strands` | Python, Strands harness | REQ-RUN-001–003, 006, 008 |
| Policy (`sdlc_policy`) | Policy engine (Strands-free) and the Cedar bundle compiler | Python, Cedar | REQ-POL-* |
| State (`sdlc_state`) | `.harness/` files and the state branch; gate verification; evidence; audit chain; run records | Python, git | REQ-STA-*, carried ORC/GOV |
| CLI (`sdlc`) | The same operations for people and CI; the sandbox-safe analysis commands for agents | Python | carried ORC/DST/RE |
| Run sandbox | One hardened container per node run from the runner image (§6.5) | Docker | REQ-RUN-004, NFR-015 |
| Delivery sandbox | One isolated container engine per delivery check or container test (§6.9) | gVisor, microVM or separate host (M01 S-12) | REQ-RUN-016 |
| Gateway | Model and MCP routing, per-run keys, budgets, audit, region pinning, kill switch | LiteLLM (carried) | REQ-RUN-006, REQ-SEC-008, carried MDL/MCP |
| Key broker | Holds the gateway admin key; mints and revokes per-run keys within given limits | Python | REQ-SEC-008 |
| `code-intel` MCP | Code graph and reverse-engineering queries, inside each run's sandbox (§6.8) | TypeScript (carried) | carried RE |
| `model-tasks` MCP | Bounded summarise, classify and extract steps through the gateway | TypeScript (carried) | carried REQ-MDL-006 |
| Egress proxy | The only route out of sandboxes and the worker | carried | carried SEC-003 |
| OpenTelemetry collector | Traces and metrics, one trace per change | carried | carried OBS |
| Secret store | App keys, OIDC secret, gateway admin key, encrypted per-person tokens (§10.1) | Docker secrets locally; a managed store later | REQ-SEC-007 |

## 5. Repository layout

```text
backend/                 uv workspace
  sdlc_core/             schemas (Pydantic), definitions and governance loaders, profiles, gate catalogue
  sdlc_state/            .harness/ state, state branch, gate verify, evidence, audit chain, run records
  sdlc_policy/           policy engine, Cedar bundle compiler, ported rules (no Strands import)
  sdlc_runtime/          the only `strands` importer: agent builder, adapters, model, sandboxes, sessions
  sdlc_tools/            typed tools (no Strands import)
  sdlc_worker/           run slots, containers, keys, worktrees and git, event stream, resume
  sdlc_api/              FastAPI app: auth, roles, REST, events, configuration PRs
  sdlc_cli/              the `sdlc` command
console/                 TypeScript console (pnpm)
definitions/             agents/, skills/, profiles/, templates/   (carried content, prompts rewritten)
governance/              models.yaml, mcp-registry.yaml, mcp-access.yaml, build-hosts.yaml
mcp/code-intel/          carried TypeScript MCP server
mcp/model-tasks/         carried TypeScript MCP server
evals/  fixtures/        carried cases and sample repositories
docker/                  runner image, Compose stack, egress proxy, gateway
deploy/helm/             Kubernetes (M15)
docs/  plan/  tools/
```

Package and command names (`sdlc_*`, `sdlc`) are P-04 (proposed). Import rules, enforced in CI by an import-linter contract: `strands` only in `sdlc_runtime`; `.harness/` writes
only in `sdlc_state`; credentials only in `sdlc_worker` and `sdlc_api`.

## 6. Node runs

![Node run](../architecture/png/a03-node-run.png)

### 6.1 Lifecycle

Numbers match diagram A03.

1. **Start.** An entry point (§6.4) asks the API for a run: the orchestrator for a change, or a node the
   orchestrator dispatched (P-01, proposed). The API checks the caller's role and records the request through
   `sdlc_state`, so the queue survives a restart (REQ-STA-005).
2. **Claim.** A worker slot takes the run, claims the node (lease in `plan.json`, as in sdlc-harness), mints the
   run's gateway key (§12) and writes the run start record (`runs/<run-id>.json`) with the definitions commit,
   agent, model alias, Strands version and policy bundle hash (REQ-RUN-002).
3. **Prepare.** The worker fetches the repository into a git directory of the run's own (one per run, so a run sees
   no other run's branches, NFR-015), checks out the node's worktree on its
   node branch (carried three-level branching, §6.6), starts the run container (§6.5) and opens the run's session
   directory on the run volume.
4. **Build.** `sdlc_runtime` builds the agent (§6.2).
5. **Execute.** The agent works. Every tool call passes the policy plugin (§9). Shell and file tools execute in the
   container; typed tools go to the worker; MCP calls go to the gateway, or to `code-intel` inside the container.
   Events stream to the API (REQ-RUN-010).
   - **5a. Pause.** A call that needs a person raises an interrupt; the session snapshot keeps it. The worker
     removes the container, keeps the worktree on the run volume and releases the slot. An approver's decision
     resumes the run in a new container on the same worktree (§9.4).
6. **Finish.** Stop rules apply (§9.3). The worker records the run end, closes the audit chain segment, revokes the
   run's key and removes the container.
7. **Next.** The orchestrator sees the node's new status and dispatches the next ready nodes.

### 6.2 Building a node's agent

Option names are from the Strands harness configuration reference; values marked (M01) are confirmed by the spike.
The fixed defaults are P-03 (proposed, REQ-RUN-003).

```python
# sdlc_runtime/build.py — shape, not final code
agent = create_harness(
    model=gateway_model(alias=defn.model, run_key=run.gateway_key, tags=spend_tags, trace=trace_ctx),  # §12
    instructions=render_instructions(defn, change, node),   # rewritten definition body + node inputs (REQ-RUN-014)
    builtin_tools=builtin_tools_for(defn),                  # e.g. ["shell", "read", "write", "edit"]; never
                                                            # "subagent", "programmatic_tool_caller", "web_search"
    tools=[as_strands_tool(t) for t in typed_tools_for(defn, node)],   # sdlc_tools, filtered by role and gates
    mcp_servers=mcp_config_for(defn, run),                  # grant ∩ definition; gateway, plus code-intel (§6.8)
    skills=skill_dirs_for(defn),                            # definitions/skills/<name> folders, agentskills.io
    plugins=[as_strands_plugin(policy_engine)],             # ADR-0005
    session={"id": run.session_id, "dir": run.session_dir}, # run volume, outside every repository
    memory=False,                                           # off (M01: exact "off" value)
    background_tasks=None,                                  # off (M01: exact "off" value)
    builtin_plugins=["environment"],                        # environment only; must describe the sandbox's
                                                            # /workspace and its AGENTS.md, not the worker (M01 S-01)
    sandbox=DockerSandbox(run.container_id, working_dir="/workspace", user="harness"),  # passed through (M01)
)
```

| Definition field (carried) | Strands setting |
|----------------------------|-----------------|
| body, mission, rubric | `instructions`, rewritten to use typed tools (REQ-RUN-014) |
| `model: harness/<alias>` | `model` built for the gateway from the alias's `strands` binding |
| `tools: [Read, Write, Edit, Bash, Grep, Glob, WebFetch]` | `read`, `write`, `edit`, `shell` (Grep and Glob as read-only shell commands), `web_fetch` |
| `bashAllow` | Cedar grants on command prefixes (§9.2), per `docs/sdd/command-map.md` |
| `readOnly: true` | no `write` or `edit`; read-only worktree mount; writes only through `record_verdict` |
| `mcp: [server]` | `mcp_servers`, intersected with `governance/mcp-access.yaml` |
| `skills: [name]` | `skills` folders |
| `gates.produces` | which `record_verdict` and `record_gate` calls the agent may make |
| `isolation`, `executors` | not used: every node run is isolated (REQ-RUN-008) |
| `modes` | carried: which modes may use the agent |

A golden test per agent pins the resulting configuration (carried REQ-QA-002 as changed).

### 6.3 The orchestrator

The orchestrator is a node run like any other, with no shell write access and with the plan, dispatch, PR and merge
tools. It reads state, asks Phase 0 questions (through `ask_clarifications`), extends the plan, dispatches ready
nodes, waits for them, opens phase and change PRs and requests merges. It never hosts another agent in its own
process (P-01, proposed): sub-agents are node runs, each with a fresh conversation, which is what the fresh-context
review rules need.

### 6.4 Entry points

| Entry point | Who | Authentication | Notes |
|-------------|-----|----------------|-------|
| Console | people | OIDC session | REQ-CON-004 |
| `sdlc` CLI | people, scripts | OIDC device flow (`sdlc login`), short-lived API token | same API as the console |
| GitHub Actions | label `harness:run` or a `/harness` comment | GitHub Actions OIDC token, verified by the API (issuer, repository, workflow) | v1: self-hosted runner beside the Compose stack (P-07, proposed). The workflow skips forks; the API refuses actors who are not `operator`s in the squad file (REQ-RUN-011, carried REQ-SEC-002) |
| Local mode `sdlc run --node <id> --local` | developers of this repository | a test GitHub App and a test gateway key, never the developer's own credentials | Runs the worker in-process with the same runtime and policy, for tests and M06 before the API exists. It refuses any repository whose remote is not a local bare repository or a repository of the test organisation, and refuses the regulated profile |

### 6.5 Sandbox hardening

The worker starts each run container with: a non-root user; `--cap-drop=ALL`; `no-new-privileges`; no Docker socket;
a read-only root filesystem with a `tmpfs` scratch area; CPU, memory, process-count and wall-time limits; the
worktree mounted at `/workspace` (read-only for read-only agents) and the run's git directory mounted read-only; and
an internal network whose only reachable host is the egress proxy. No environment variable or file carries a
credential. Each limit has a test (REQ-RUN-004). The container is removed when the run finishes or pauses.

### 6.6 Git across the sandbox boundary

The sandbox can write the worktree, so anything in it is untrusted. The worker:

- keeps the repository's git directory outside the sandbox and passes it explicitly (`GIT_DIR`, `GIT_WORK_TREE`),
  never following a `.git` file found in the worktree;
- runs every git command with `core.hooksPath` pointing at an empty folder, `core.fsmonitor=false`, no filter or diff
  drivers, `protocol.file.allow=never`, and no submodule recursion;
- stages only the paths the `commit` call names, after policy has checked them, and scans the staged diff for
  secrets before committing;
- mounts the git directory read-only into the sandbox, so agents can run `git status`, `diff`, `log` and `show`.

Policy denies writes under `.git` from any tool. Tests plant a hook, an `fsmonitor` setting, a filter, an
attributes file and a `gitdir:` redirect, and check none runs on the worker (REQ-RUN-007).

### 6.7 Budgets

The run budget comes from the node (default per agent), the plan budget from the plan (carried REQ-ORC-011), the
squad budget from the gateway. The policy engine tracks spend from each model call (`AfterModelCallEvent`). At the
run or plan budget it allows only read and state tools, tells the agent to record where it stopped, and the run
ends `paused-budget`. The run's gateway key has the run budget as its own limit, so a run that keeps going is cut
off by the gateway (REQ-RUN-013, REQ-SEC-008).

### 6.8 Per-run MCP servers

`code-intel` reads the worktree and `.harness/re/`, so it runs inside the run's container as a stdio MCP server:
the runtime starts it with `docker exec -i <container> code-intel-mcp` (M01 S-11). It therefore sees only that run.
Shared MCP servers (GitHub, Jira, Figma, `model-tasks`) are reached through the gateway with the run's key.

### 6.9 Delivery sandbox (P-06, proposed)

`delivery_verify` (carried REQ-AGT-014) and tests that need containers ask the worker for a delivery sandbox: a
container engine started for that check alone, with the worktree copied in read-only, no credentials, egress through
the proxy, and the carried rule that Compose settings reaching outside the repository are refused. The worker returns
the report and removes the sandbox. No Docker socket is ever reachable from a run sandbox.

A container engine inside a container usually needs privileges the run sandbox forbids, so the delivery sandbox gets
its isolation from a stronger boundary, not from relaxed container settings: a user-space kernel (gVisor), a microVM
(Firecracker or Kata) or a separate build host. It must meet REQ-RUN-004's bar — no route to the worker, the gateway,
the Docker API or other runs, resource limits, never a privileged container on the worker host. M01 S-12 picks the
option; if none meets the bar locally, the delivery check runs only in the product's own CI and the delivery node
records that (REQ-RUN-016).

## 7. Typed tools

`docs/sdd/command-map.md` (generated from the carried agent definitions) maps every carried agent command to a typed
tool, a sandbox command or nothing. The typed tools, by group:

| Group | Tools | Main callers |
|-------|-------|--------------|
| Plan | `plan_create`, `plan_status`, `plan_next`, `plan_extend`, `plan_md`, `plan_validate`, `plan_reopen`, `dispatch_node`, `await_nodes`, `node_complete` | orchestrator; `plan_status` all |
| Clarify and freeze | `ask_clarifications`, `freeze`, `chain_stamp`, `docs_render` | orchestrator |
| Gates and evidence | `record_verdict`, `record_gate`, `gate_verify`, `conformance_build`, `trace_build`, `evidence_attach`, `evidence_build`, `rules_register` | agents whose `gates.produces` names the gate; reviewers |
| Git and GitHub | `commit`, `push`, `pr_open`, `pr_edit`, `pr_ready`, `pr_comment`, `pr_status`, `issue_view`, `issue_create`, `issue_comment`, `ci_status`, `merge_request` | writer nodes (`commit`, `push`); orchestrator |
| Release | `release_assemble`, `release_record`, `release_status`, `ci_dispatch`, `delivery_verify` | release-manager; security-reviewer (`delivery_verify`) |
| Features and squad | `feature_start`, `feature_status`, `feature_sync`, `feature_overlaps`, `squad_status` | orchestrator |
| MCP registry | `mcp_*` | mcp-engineer (later, carried REQ-MCP-006) |

Each tool has a Pydantic input schema, its own tests and a policy entry. None takes a credential or a URL. Tools that
change something outside the run carry an operation key recorded in the run record; a repeated key returns the first
result (REQ-RUN-015).

## 8. State

The `.harness/` layout, the state branch, change IDs, leases, freeze records, verdicts, evidence and the audit chain
carry over from `carried/SH-02-orchestration-and-state.md` and `carried/SH-10-governance-and-security.md`.
`sdlc_state` ports them with their tests (§16). Additions:

- **Run records** (`.harness/changes/<id>/runs/<run-id>.json`): request, start, end, agent, definitions commit, model
  alias and model, Strands version, policy bundle hash, operation keys, outcome, spend, trace and span IDs.
- **Run queue**: derived, never stored separately — ready nodes in `plan.json`, run requests recorded by the API
  and by `dispatch_node`, and paused runs on the run volume (REQ-STA-005).
- **Run-local state** on the run volume: `sessions/<run-id>/` (Strands snapshot, interrupts, offloaded results) and
  the worktrees of paused runs. Never read by a gate; deleted after the retention period (Q-04).

The API keeps a read cache keyed by commit, built from `git fetch`; it can be deleted at any time (ADR-0003).

## 9. Policy

![Policy decision](../architecture/png/a04-policy-decision.png)

### 9.1 Engine and plugin

`sdlc_policy` holds a Strands-free engine: `decide(call, run) -> Allow | Deny(reason) | AskPerson(reason)`,
`after_call(...)`, `after_turn(...) -> Finish | Resume(reason) | Block(reason)`. `sdlc_runtime` adapts it into one
Strands `Plugin` with `@hook` methods (REQ-RUN-001):

| Event | Adapter does |
|-------|--------------|
| `BeforeToolCallEvent` | `cancel_tool = reason` on Deny; `event.interrupt(...)` on AskPerson |
| `AfterToolCallEvent` | audit the result (hashes and pointers only, carried content policy) |
| `AfterModelCallEvent` | spend accounting for budgets (§6.7) |
| `AfterInvocationEvent` | stop rules: `resume` with the reason, up to the bound, else end the run `blocked` |

`init_agent` binds the run's identity, change and node so every decision is keyed to the run.

### 9.2 Static permissions (Cedar)

The compiler reads every definition, `governance/` file and the command map, and writes one bundle per definitions
commit:

- **Principal**: `Agent::"<plugin>/<agent>"` with attributes `squad`, `role`, `profile`, `readOnly`.
- **Action**: `Action::"<tool>"` for built-in, typed and MCP tools (`mcp:<server>:<tool>`).
- **Context**: `command` (first tokens of a shell line), `paths`, `branch`, `risk` (from the MCP registry),
  `destination` (for `web_fetch`).
- **Default deny**, with `forbid` rules no grant can override: `git commit`, `git push`, `gh`, state-changing
  `sdlc` commands and credential paths in the shell; writes under `.git` or outside the worktree.

### 9.3 Stateful rules

Ported from sdlc-harness `hooks-runtime`, with their test cases:

| sdlc-harness hook | Rule here | On |
|-------------------|-----------|----|
| `deny-default-branch` | no commit or push on protected or state branches; a writer commits only on its node branch | `commit`, `push` |
| `spec-integrity` | no write to files frozen by an open change | `write`, `edit`, `commit` |
| `deny-secrets` | no secret patterns in written content or in a commit's staged diff | `write`, `edit`, `commit` |
| `cost-guard` | at the run or plan budget, only read and state tools (§6.7) | all |
| `deny-direct-merge` | merges only through `merge_request` | `shell`, MCP |
| `deny-agent-approval` | no review writes by any agent | MCP, `shell` |
| `checkout-scope` | no reads or writes outside the run's worktree | `read`, `write`, `edit`, `shell` |
| `mcp-allowlist` | MCP tools and scope parameters within the squad's grant (the gateway enforces it too, §12) | MCP |
| `bash-allowlist` | Cedar command grants (§9.2) | `shell` |
| `require-verdict` | orchestrator cannot finish with dispatched nodes open | after the turn |
| `verdict-written` | reviewer cannot finish without its verdict | after the turn |
| `audit-log`, `agent-session` | the audit chain and run identity | after each call, init |
| `node-worktree` | replaced by the worker's worktree preparation (§6.1) | — |

Rules that existed only to work around Claude Code or Copilot payloads, aliases and wrappers are not ported: those
operations are typed tools now (ADR-0006).

### 9.4 People in the loop

A call that needs a person — by MCP risk class, profile (Q-08) and agent grant — raises `event.interrupt` with a JSON
reason (tool, argument summary, rule). The session snapshot keeps the pending interrupt, so the worker can release the
slot and resume later, even after a restart (session managers persist interrupt state; M01 S-03 confirms it with our
settings). The console shows it to approvers; the decision returns as an interrupt response; the hook receives it
and allows or cancels the call. In the regulated profile the run's requester cannot decide (REQ-APR-004).

### 9.5 Audit

Each decision appends a record to the run's hash-chained segment (carried format,
`carried/SH-10-governance-and-security.md` §9) with the rule or person, the trace and span IDs, and hashes and
pointers, never content. `sdlc audit verify` checks the chain.

## 10. Approvals and identity

- **Gates of record** are GitHub reviews and environment approvals (ADR-0004). Branch protection and CODEOWNERS are
  required on every onboarded repository (P-05, proposed; Q-09). The console's inbox reads pending reviews from
  GitHub with the signed-in person's token and links to them.
- **Agents** act as the squad's GitHub App (commits, pushes, PRs, issue comments). CODEOWNER reviews by people are
  required, so the App can never approve its own work, and the policy forbids review writes anyway.
- **People** sign in to the console with OIDC (Dex locally; identity provider per Q-06). To answer clarifications as
  themselves, they also connect GitHub; that token is used only for that person's own actions.
- **Configuration PRs** on this repository are opened by a separate config App (§11.3).

### 10.1 Server state and credentials

| Item | Where | Protection | Rotation | After a restart |
|------|-------|------------|----------|-----------------|
| Squad GitHub App private key | secret store | read by the worker only | per runbook; GitHub Apps allow two active keys | reloaded |
| Config GitHub App private key | secret store | read by the API only | per runbook | reloaded |
| OIDC client secret | secret store | read by the API only | per runbook | reloaded |
| Gateway admin key | secret store | read only by the key broker, a small service beside the gateway that mints run keys within the limits it is given; the worker, which runs agent loops on untrusted model output, holds only a credential to call the broker | per runbook | reloaded |
| Per-run gateway keys | worker memory | scoped to one run (§12) | revoked at run end | re-minted on resume |
| Per-person GitHub tokens | API volume | encrypted at rest with a key from the secret store; used only for that person | refreshed; revoked on sign-out | kept |
| Run queue | derived from state (§8) | — | — | rebuilt |

Locally the secret store is Docker secrets (files mounted read-only); on Kubernetes, Kubernetes secrets or an external
store (M15). This table replaces the credential inventory in `carried/SH-10-governance-and-security.md`
(carried REQ-SEC-004).

## 11. Console and API

### 11.1 Pages

| Page | Shows | Actions (role) |
|------|-------|----------------|
| Changes | changes by phase, gates, PRs, spend, blockers | start a change from a request, an intent or a Jira feature (operator) |
| Change | plan DAG, nodes, runs, gates, PR links | resume, pause, stop (operator) |
| Run | live or replayed events, policy decisions, spend | stop (operator) |
| Trace | the change's trace (carried REQ-OBS-004) | — |
| Inbox | paused tool calls; GitHub reviews waiting on me | approve, deny (approver) |
| Clarifications | Phase 0 questions | answer (requester) |
| Squad | roster, WIP, budgets, features and intents by phase (carried REQ-SQD-009) | assign intents and features; edit squad → PR (maintainer) |
| Repositories | onboarded repos, detect results | onboard (operator) |
| Agents, Skills, MCP grants, Permissions, Profiles | registry with history | propose change → PR (maintainer) |
| Models, MCP registry | register and registry with history | propose change → PR (platform-admin) |

### 11.2 API

REST under `/api/v1`, JSON bodies validated by the shared Pydantic models; events over server-sent events at
`/api/v1/runs/{id}/events`. Every route declares the role it needs; a test enumerates routes against the role matrix
(REQ-CON-001). Main resources: `changes`, `changes/{id}/plan`, `runs`, `interrupts`, `clarifications`, `squads`,
`intents`, `repositories`, `registry/{kind}`, `proposals` (configuration PRs).

### 11.3 Configuration changes

An editor sends a proposal; the API validates it with the loaders the runtime uses, renders the diff, creates a branch
`config/<kind>-<slug>` with the **config App** (a GitHub App installed only on this repository), commits with the
person as co-author and a `Proposed-by: <login>` trailer, and opens a PR. CI runs schema checks, compiles the policy
bundle, runs the changed agents' evals, and runs the required `proposer-not-approver` check, which fails while the only
approving reviews are by the proposer. CODEOWNERS names maintainers for definitions and platform-admins for
`governance/models.yaml` and `governance/mcp-registry.yaml` (REQ-POL-008, REQ-CON-007…009). Squad file edits go the
same way to the onboarded repository.

### 11.4 Performance

Plan views read from the commit-keyed cache (§8); plan endpoints page nodes and runs; the console renders the DAG
incrementally. NFR-014 is measured on a 100-node fixture plan in Playwright, with cold and warm cache.

### 11.5 Accessibility

The console uses an accessible component library, semantic HTML and visible focus; every page has keyboard paths and
labelled controls; Playwright runs axe on every page and CI fails on violations; each milestone that adds pages
records a manual keyboard and screen-reader pass (REQ-CON-011).

## 12. Models and the gateway

Each alias in `governance/models.yaml` gets a `strands` binding (provider, gateway model name, region data). For each
run the worker mints a gateway key limited to the agent's alias models, its MCP grants (so the gateway enforces MCP
access per role, carried REQ-MCP-002/003 and REQ-SEC-005), and the run budget, and revokes it at run end
(REQ-SEC-008; M01 S-14). The worker asks the key broker for each key (§10.1); it never holds the gateway admin key. The runtime builds the Strands model against the gateway (LiteLLM-compatible; M01 S-05 picks
the provider class) with the run key, spend tags and `traceparent` on each call. Provider endpoints are not on the
worker's egress list.

## 13. Deployment

- **Local (v1)**: Compose services — console, API, worker, gateway, egress proxy, OpenTelemetry collector, Dex — and
  Docker secrets. The worker uses the Docker API to start run containers and delivery sandboxes. A self-hosted Actions
  runner beside the stack serves the Actions entry point (P-07, proposed).
- **macOS (later, Q-05)**: SSH sandbox to a host in `governance/build-hosts.yaml`, one isolated user and folder per run.
- **Kubernetes (M15, NFR-016)**: API and console as Deployments; each node run as a Job; a custom Strands sandbox
  that executes in the Job's pod; secrets from Kubernetes or an external store; Helm chart. Own ADR.

Container start latency per node is measured in M01 (S-06); a warm pool is decided in M07 from that result.

## 14. Observability

One trace per change (carried ADR-0017): the worker opens spans for the change, phase, node run and typed tool calls;
the runtime exports Strands telemetry into the same trace; the gateway's spans join through `traceparent`. Records
hold hashes and pointers, never content (carried content policy).

## 15. Greenfield and brownfield

The modes (`greenfield`, `brownfield`, `as-is`, `migration`, `upgrade`), the brownfield chain (discover → map →
extract rules → SME review → document → plan migration → characterise → migrate) and the agents that serve them carry
over (carried REQ-ORC-007, RE, MIG). Console entry points: **Onboard repository** (`sdlc detect`, then an onboarding
PR from `sdlc init`), **New change** (request, intent or Jira feature), **Document as-is**, **Plan migration**,
**Upgrade**.

## 16. Porting plan

| From sdlc-harness | To | How |
|-------------------|----|-----|
| `definitions/agents/**` | `definitions/agents/**` | copy; remove Claude Code and Copilot-only fields; rewrite bodies to the command map (REQ-RUN-014), then meet each agent's eval threshold |
| `definitions/skills/**` (63) | `definitions/skills/**` | copy; rewrite only skills that name `harness` or `gh` commands |
| `definitions/profiles/*.yaml` | same | copy; drop plugin references |
| `governance/*.yaml` | same | copy; add `strands` bindings; add `build-hosts.yaml` |
| `packages/core` schemas | `sdlc_core` | JSON Schema → Pydantic; validate every fixture's files |
| `packages/cli` state and gate logic | `sdlc_state`, `sdlc_cli`, `sdlc_tools` | port tests first, then code |
| `packages/hooks-runtime` | `sdlc_policy` | port each hook's cases as tool-call cases, then the rule |
| `packages/code-intel-mcp`, `packages/model-tasks-mcp` | `mcp/code-intel`, `mcp/model-tasks` | copy as is |
| `evals/**`, `fixtures/**` | same | copy; eval runner rewritten on Strands |
| `docker/**` | `docker/**` | runner image, gateway, proxy and Compose kept (`carried/SH-04`, `carried/SH-08`); devcontainer and Copilot setup removed |
| `packages/generator`, `plugins/**`, marketplace | — | not ported |

## 17. Risks and the M01 spike

| ID | Question | Pass when |
|----|----------|-----------|
| S-01 | Does `create_harness` pass `sandbox`, `plugins`, a session manager and our tool lists through unchanged? What values turn memory and background tasks off? Does the environment plugin describe the sandbox's working folder and its `AGENTS.md`, or the worker's? | A built agent shows each setting; no `.agent/` folder appears in the worktree; the agent's environment text names `/workspace` and the product's `AGENTS.md` |
| S-02 | Does a plugin's `BeforeToolCallEvent` hook see every tool — built-in, typed and MCP — and does `cancel_tool` stop each? | Denial test for each tool kind |
| S-03 | Do interrupts survive a worker restart with our session settings, and does resuming return the response to the hook? | Kill-and-resume test |
| S-04 | Does `AfterInvocationEvent.resume` re-prompt with our reason, and can we bound it? | Stop-rule tests |
| S-05 | Which Strands model provider works through our LiteLLM gateway with spend tags and `traceparent`? | Gateway shows tags and trace on every call |
| S-06 | Docker sandbox with the hardened run container: latency per node, file and shell tools as a non-root user, no host access | Host canary untouched; container start under 10 s |
| S-07 | Cedar in Python: evaluation time per call | p95 under 20 ms for the full bundle |
| S-08 | Skills from many folders; metadata only up front | Agent loads the right skill on demand |
| S-09 | Streaming events from the agent to SSE without blocking the loop | Events in the console within 2 s |
| S-10 | Version pinning and upgrade cost: diff of two harness releases against our tests | Upgrade playbook written |
| S-11 | `code-intel` as a stdio MCP server through `docker exec` inside the run container | Queries answer from the run's worktree only |
| S-12 | A delivery sandbox (gVisor, microVM or separate host) that builds images and brings a Compose stack up while meeting REQ-RUN-004's bar | Fixture delivery check passes; isolation tests of REQ-RUN-016 pass |
| S-13 | Git boundary: planted hook, `fsmonitor`, filter, attributes and `gitdir:` redirect | None runs on the worker |
| S-14 | Per-run gateway keys: mint, scope to models and MCP tools, budget, revoke | Out-of-grant call refused; key dead after the run |

Other risks: the Python port of the state engine is large (mitigation: tests first, fixture parity); rewriting the
carried prompts can lower agent quality (mitigation: eval parity per agent, REQ-RUN-014); container start latency on
many small nodes (mitigation: a warm pool if S-06 says so).

## 18. Requirement coverage

| Requirements | Sections |
|--------------|----------|
| REQ-RUN-001…003, 006, 008, 014 | 6.2, 6.3, 12, 16 |
| REQ-RUN-004, 005, 016 | 6.5, 6.9, 13 |
| REQ-RUN-007, 015 | 6.6, 7 |
| REQ-RUN-009…013 | 6.1, 6.4, 6.7, 8 |
| REQ-POL-001…007 | 9 |
| REQ-POL-008 | 11.3 |
| REQ-STA-001…005 | 8 |
| REQ-APR-001…004 | 9.4, 10 |
| REQ-SEC-007, 008 | 10.1, 12 |
| REQ-CON-001…009 | 11.1–11.3 |
| REQ-CON-010, 011 | 11.1, 11.5 |
| NFR-012 | 1, 17 (S-10); ADR-0001 |
| NFR-013 | 6.1, 8, 10.1 |
| NFR-014 | 11.4 |
| NFR-015 | 6.5, 6.8, 12 |
| NFR-016 | 13 |
| Carried ORC, AGT, GOV, SEC | 6–10; `carried/SH-01`, `SH-02`, `SH-10` |
| Carried RE, MIG, DOC | 6.8, 15; `carried/SH-05`, `SH-06`, `SH-07` |
| Carried MDL, MCP, OBS | 12, 14; `carried/SH-04`, `SH-13` |
| Carried PLT-007, QA, DST, SQD | 13, 16; `carried/SH-08`, `SH-11`, `SH-12` |
| Carried NFR-001…011 | 13 (001), 14 (002), 15 and `carried/SH-05` (003), 6.7 (004), 15 (005), 6.2 (006), 16 (007), 12 (008), 11.5 (009), `carried/SH-10` (010), 8 run records (011) |
