---
title: Software design document — strands-sdlc-harness
status: Draft v0.1 — not frozen (freeze in M00)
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

Items marked **(M01)** depend on the spike in §17 and are confirmed or corrected there before the freeze.

## 2. Decisions at a glance

| Topic | Decision | Record |
|-------|----------|--------|
| Runtime | Strands Python harness, pinned; only `sdlc_runtime` imports it | ADR-0001 |
| Languages | Python backend, TypeScript console; `code-intel` stays a TypeScript MCP server | ADR-0002 |
| State | `.harness/` files in git; run-local state on the run volume | ADR-0003 |
| Approvals | GitHub reviews of record; the console mirrors them | ADR-0004 |
| Policy | One Strands plugin: fail closed → Cedar → stateful rules → people → audit | ADR-0005 |
| Credentials | Typed tools run by the worker; nothing secret in the sandbox | ADR-0006 |
| Isolation | One container per node run, from the runner image | ADR-0007 |
| Configuration | Definitions loaded at a pinned commit; console edits are PRs | ADR-0008 |
| Models | Aliases through the central gateway, one `strands` binding | ADR-0009 |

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
| Console | Changes, runs, approvals inbox, clarifications, registry editors, trace view | TypeScript, React, Vite | REQ-CON-* |
| Control API | OIDC sign-in, role checks, REST and server-sent events, reads state from git, opens configuration PRs, enqueues runs | Python, FastAPI | REQ-CON-*, REQ-STA-003 |
| Worker | Run slots, per-run container lifecycle, worktrees, executes typed tools with the squad's credentials, streams events, resumes runs | Python | REQ-RUN-004, 007, 009–013 |
| Runtime (`sdlc_runtime`) | Builds each node's Strands harness agent from its definition; the only importer of `strands` | Python, Strands harness | REQ-RUN-001–003, 006, 008 |
| Policy (`sdlc_policy`) | The policy plugin and the Cedar bundle compiler | Python, Cedar | REQ-POL-* |
| State (`sdlc_state`) | Reads and writes `.harness/` files and the state branch; gate verification; evidence; audit chain | Python, git | REQ-STA-*, carried ORC/GOV |
| CLI (`sdlc`) | The same operations for people and CI: `detect`, `init`, `plan`, `gate`, `freeze`, `audit`, `evals`, `run` | Python | carried ORC/DST |
| Run sandbox | One container per node run from the runner image; only the run's worktree mounted; egress through the proxy | Docker | REQ-RUN-004, NFR-015 |
| Gateway | Model and MCP routing, keys, budgets, audit, region pinning, kill switch | LiteLLM (carried) | REQ-RUN-006, carried MDL/MCP |
| `code-intel` MCP | Code graph and reverse-engineering queries | TypeScript (carried) | carried RE |
| Egress proxy | Allowlisted outbound traffic from sandboxes and the worker | carried | carried SEC-003 |
| OpenTelemetry collector | Traces and metrics, one trace per change | carried | carried OBS |

## 5. Repository layout

```text
backend/                 uv workspace
  sdlc_core/             schemas (Pydantic), definitions and governance loaders, profiles, gate catalogue
  sdlc_state/            .harness/ state, state branch, gate verify, evidence, audit chain
  sdlc_policy/           policy plugin, Cedar bundle compiler, ported rules
  sdlc_runtime/          the only `strands` importer: agent builder, model, sandbox, sessions
  sdlc_tools/            typed tools (plan, gates, git, pull requests, dispatch)
  sdlc_worker/           run slots, containers, worktrees, event stream, resume
  sdlc_api/              FastAPI app: auth, roles, REST, events, configuration PRs
  sdlc_cli/              the `sdlc` command
console/                 TypeScript console (pnpm)
definitions/             agents/, skills/, profiles/, templates/   (carried content)
governance/              models.yaml, mcp-registry.yaml, mcp-access.yaml, build-hosts.yaml
mcp/code-intel/          carried TypeScript MCP server
evals/  fixtures/        carried cases and sample repositories
docker/                  runner image, Compose stack, egress proxy, gateway
docs/  plan/  tools/
```

Import rules (enforced in CI): `strands` only in `sdlc_runtime`; `.harness/` writes only in `sdlc_state`;
credentials only in `sdlc_worker` and `sdlc_api`.

## 6. Node runs

![Node run](../architecture/png/a03-node-run.png)

### 6.1 Lifecycle

1. **Start.** The console, the CLI or a workflow asks the API for a run: the orchestrator for a change, or a
   node the orchestrator dispatched (P-01). The API checks the caller's role and enqueues it.
2. **Claim.** A worker slot takes the run, claims the node through `sdlc_state` (lease in `plan.json`, as in
   sdlc-harness), and records the run start (`runs/<run-id>.json`) with the definitions commit, agent, model
   alias, Strands version and policy bundle hash (REQ-RUN-002).
3. **Prepare.** The worker fetches the repository, creates the node's worktree on its node branch (carried
   three-level branching), starts the run container from the runner image with only that worktree mounted, and
   opens the run's session directory on the run volume.
4. **Build.** `sdlc_runtime` builds the agent (§6.2) with the policy plugin attached.
5. **Execute.** The agent works. Shell and file tools execute in the container; typed tools go to the worker;
   MCP calls go to the gateway. Every event streams to the API (REQ-RUN-010).
6. **Pause.** A call that needs a person raises an interrupt; the session snapshot keeps it; the run releases its
   slot and waits. An approver's decision in the console resumes it (§9.4).
7. **Finish.** Stop rules apply (§9.3). The worker records the run end, closes the audit chain segment, removes
   the container, and the orchestrator sees the node's new status.

### 6.2 Building a node's agent

The definition's frontmatter maps to harness options. Option names are from the Strands harness configuration
reference; values marked (M01) are confirmed by the spike.

```python
# sdlc_runtime/build.py — shape, not final code
agent = create_harness(
    model=gateway_model(alias=defn.model, squad=squad, tags=spend_tags, trace=trace_ctx),  # ADR-0009
    instructions=render_instructions(defn, change, node),   # definition body + node inputs; harness contract kept
    builtin_tools=builtin_tools_for(defn),                  # e.g. ["shell", "read", "write", "edit"]; never
                                                            # "subagent", "programmatic_tool_caller", "web_search"
    tools=typed_tools_for(defn, node),                      # sdlc_tools, filtered by role and gates (§7)
    mcp_servers=mcp_config_for(defn, squad),                # grant ∩ definition, all via the gateway
    skills=skill_dirs_for(defn),                            # definitions/skills/<name> folders, agentskills.io
    plugins=[PolicyPlugin(bundle, state, run)],             # ADR-0005
    session={"id": run.session_id, "dir": run.session_dir}, # run volume, outside every repository
    memory=False,                                           # off (M01: exact "off" value)
    builtin_plugins=["environment"],                        # environment only; todos left off
    sandbox=DockerSandbox(run.container_id, working_dir="/workspace"),  # passed through to Agent (M01)
)
```

| Definition field (carried) | Strands setting |
|----------------------------|-----------------|
| body, `mission`, rubric | `instructions` |
| `model: harness/<alias>` | `model` built for the gateway from the alias's `strands` binding |
| `tools: [Read, Write, Edit, Bash, Grep, Glob, WebFetch]` | `read`, `write`, `edit`, `shell` (Grep and Glob as read-only shell commands), `web_fetch` |
| `bashAllow` | Cedar grants on command prefixes (§9.2) |
| `readOnly: true` | no `write` or `edit`; writable paths limited to its verdict files |
| `mcp: [server]` | `mcp_servers`, intersected with `governance/mcp-access.yaml` |
| `skills: [name]` | `skills` folders |
| `gates.produces` | which `record_verdict` and `record_gate` calls the agent may make |
| `isolation`, `executors` | ignored: every node run is isolated (REQ-RUN-008) |
| `modes` | carried: which modes may use the agent |

A golden test per agent pins the resulting configuration (REQ-QA-002 as changed).

### 6.3 The orchestrator

The orchestrator is a node run like any other, with no shell write access and with the plan and dispatch tools.
It reads state, asks Phase 0 questions (written to `clarifications.md` through a typed tool), extends the plan,
dispatches ready nodes, waits for them, opens phase and change PRs and requests merges. It never hosts another
agent in its own process (P-01): sub-agents are node runs, each with a fresh conversation, which is what the
fresh-context review rules need.

## 7. Typed tools

| Tool | Who may call | What the worker does | Writes |
|------|--------------|----------------------|--------|
| `plan_status`, `plan_show` | all | reads state | — |
| `ask_clarifications` | orchestrator | appends questions | `clarifications.md` |
| `plan_extend`, `plan_md` | orchestrator | carried derivations | `plan.json`, `plan.md` |
| `dispatch_node`, `await_nodes` | orchestrator | enqueues node runs, waits on them | run records |
| `record_verdict` | reviewers whose `gates.produces` includes it | validates against schema | `verdicts/<node>.<kind>.json` |
| `record_gate` | agents whose `gates.produces` includes the gate | carried gate rules | gate records |
| `commit` | writer nodes | commits staged paths in the node worktree after policy checks paths and message | node branch |
| `push` | writer nodes, orchestrator | pushes the node, phase or change branch with the squad App token | remote branch |
| `pr_open`, `pr_status` | orchestrator | opens or reads node, phase and change PRs | PR |
| `merge_request` | orchestrator | carried `merge` rules: merges only on green checks and recorded GitHub approvals | merge |
| `node_complete` | the node's agent | carried completion checks | `plan.json` |

Each tool has a Pydantic input schema, its own tests, and a policy entry. None takes a credential or a URL.

## 8. State

The `.harness/` layout, the state branch, change IDs, leases, freeze records, verdicts, evidence and the audit
chain carry over from `carried/SH-02-orchestration-and-state.md` and `carried/SH-10-governance-and-security.md`. `sdlc_state` ports them with their tests (§16). Two
additions:

- **Run records** (`.harness/changes/<id>/runs/<run-id>.json`): run start and end, agent, definitions commit,
  model alias and model, Strands version, policy bundle hash, outcome, spend, trace and span IDs.
- **Run-local state** on the run volume: `sessions/<run-id>/` (Strands snapshot, interrupts, offloaded results).
  Never read by a gate; deleted after the retention period (Q-04).

The API keeps a read cache built from `git fetch`; it can be deleted at any time (ADR-0003).

## 9. Policy

![Policy decision](../architecture/png/a04-policy-decision.png)

### 9.1 The plugin

`PolicyPlugin` subclasses the Strands `Plugin` and registers `@hook` methods:

| Event | Use |
|-------|-----|
| `BeforeToolCallEvent` | decide each call: `cancel_tool = "<reason>"` to deny; `event.interrupt(...)` to ask a person |
| `AfterToolCallEvent` | audit the result (hashes and pointers only, carried content policy); cost accounting |
| `AfterInvocationEvent` | stop rules: set `resume` to send the agent back with the reason, up to the bound |
| `AfterModelCallEvent` | spend accounting; cost guard state |

Its `init_agent` binds the run's identity, change and node so every decision is keyed to the run.

### 9.2 Static permissions (Cedar)

The compiler reads every definition and `governance/` file and writes one bundle per definitions commit:

- **Principal**: `Agent::"<plugin>/<agent>"` with attributes `squad`, `role`, `profile`, `readOnly`.
- **Action**: `Action::"<tool>"` for built-in, typed and MCP tools (`mcp:<server>:<tool>`).
- **Context**: `command` (first tokens of a shell line), `paths`, `branch`, `risk` (from the MCP registry),
  `destination` (for `web_fetch`).
- **Default deny**; `forbid` rules for what no agent may do (`git push`, `gh`, `sdlc` and credential paths in the
  shell; writes outside the worktree).

### 9.3 Stateful rules

Ported from sdlc-harness `hooks-runtime`, with their test cases:

| sdlc-harness hook | Rule here | Event |
|-------------------|-----------|-------|
| `deny-default-branch` | no commit or push on protected or state branches; writer commits only on its node branch | Before (`commit`, `push`) |
| `spec-integrity` | no write to files frozen by an open change | Before (`write`, `edit`, `commit`) |
| `deny-secrets` | no secret patterns in written content | Before (`write`, `edit`) |
| `cost-guard` | at the plan budget, only read tools and state tools | Before (all) |
| `deny-direct-merge` | merges only through `merge_request` | Before (`shell`, MCP) |
| `deny-agent-approval` | no review writes by any agent | Before (MCP, `shell`) |
| `checkout-scope` | no reads or writes outside the run's worktree | Before (`read`, `write`, `edit`, `shell`) |
| `mcp-allowlist` | MCP tools and scope parameters within the squad's grant | Before (MCP) |
| `bash-allowlist` | carried into Cedar command grants (§9.2) | Before (`shell`) |
| `require-verdict` | orchestrator cannot finish with dispatched nodes open | After invocation |
| `verdict-written` | reviewer cannot finish without its verdict | After invocation |
| `audit-log`, `agent-session` | the audit chain and run identity | After tool, init |
| `node-worktree` | replaced by the worker's worktree preparation (§6.1) | — |

Rules that existed only to work around Claude Code or Copilot payloads, aliases and wrappers are not ported:
those operations are typed tools now (ADR-0006).

### 9.4 People in the loop

A call that needs a person — by MCP risk class, profile (Q-08) and agent grant — calls `event.interrupt` with a
JSON reason (tool, arguments summary, rule). The run's session snapshot keeps the pending interrupt, so the worker
can release the slot and resume later, even after a restart (session managers persist interrupt state; M01
confirms this with our session settings). The console shows it to approvers; the decision goes back as an
interrupt response; the hook receives it and allows or cancels the call. In the regulated profile the run's
requester cannot decide (REQ-APR-004).

### 9.5 Audit

Each decision appends a record to the run's hash-chained segment (carried format, `carried/SH-10-governance-and-security.md` §9)
with the rule or person, the trace and span IDs, and hashes and pointers, never content. `sdlc audit verify`
checks the chain.

## 10. Approvals and identity

- **Gates of record** are GitHub reviews and environment approvals (ADR-0004). The console's inbox reads them
  from GitHub with the signed-in person's token and links to them.
- **Agents** act as the squad's GitHub App (commits, pushes, PRs). Branch protection requires CODEOWNER reviews
  by people, so the App can never approve its own work, and the policy forbids review writes anyway.
- **People** sign in to the console with OIDC (Dex locally; identity provider per Q-06). To answer clarifications
  as themselves, they also connect GitHub (OAuth user token held by the API, used only for that person's actions).
- **Gateway keys**: one per squad for runs; spend is tagged with the person who started the run.

## 11. Console and API

### 11.1 Pages

| Page | Shows | Actions (role) |
|------|-------|----------------|
| Changes | changes by phase, gates, PRs, spend, blockers | start change (operator) |
| Change | plan DAG, nodes, runs, gates, PR links, trace | resume, pause, stop (operator) |
| Run | live or replayed events, policy decisions, spend | stop (operator) |
| Inbox | paused tool calls; GitHub reviews waiting on me | approve, deny (approver) |
| Clarifications | Phase 0 questions | answer (requester) |
| Repositories | onboarded repos, detect results | onboard (operator) |
| Agents, Skills, MCP, Models, Permissions, Profiles | registry with history | propose change → PR (maintainer; models and MCP: platform-admin) |

### 11.2 API

REST under `/api/v1`, JSON bodies validated by the shared Pydantic models; events over server-sent events at
`/api/v1/runs/{id}/events`. Every route declares the role it needs; a test enumerates routes against the role
matrix (REQ-CON-001). Main resources: `changes`, `changes/{id}/plan`, `runs`, `interrupts`, `clarifications`,
`repositories`, `registry/{kind}`, `proposals` (configuration PRs).

### 11.3 Configuration changes

An editor sends a proposal; the API validates it with the same loaders the runtime uses, renders the file diff,
creates a branch `config/<kind>-<slug>` on this repository with the squad App, commits as the person (co-author),
and opens a PR. CI runs schema checks, compiles the policy bundle, runs the changed agents' evals, and requires the
approvals in CODEOWNERS (REQ-POL-008, REQ-CON-007…009).

## 12. Models and the gateway

Each alias in `governance/models.yaml` gets a `strands` binding (provider, gateway model name, region data). The
runtime builds the Strands model against the gateway (LiteLLM-compatible; M01 picks the provider class), with
the squad key, spend tags and `traceparent` on each call. Provider endpoints are not on the worker's egress list.

## 13. Sandboxes and deployment

- **Local (v1)**: Compose services — console, API, worker, gateway, egress proxy, `code-intel`, OpenTelemetry
  collector, Dex. The worker uses the Docker API to start one run container per node run (ADR-0007).
- **macOS**: SSH sandbox to a host in `governance/build-hosts.yaml` (REQ-RUN-005, Q-05).
- **Kubernetes (M15)**: API and console as Deployments; each node run as a Job; a custom Strands sandbox that
  executes in the Job's pod. Helm chart. Own ADR.

## 14. Observability

One trace per change (carried ADR-0017): the worker opens spans for the change, phase, node run and typed tool
calls; the runtime exports Strands telemetry into the same trace; the gateway's spans join through
`traceparent`. Records hold hashes and pointers, never content (carried content policy).

## 15. Greenfield and brownfield

The modes (`greenfield`, `brownfield`, `as-is`, `migration`, `upgrade`), the brownfield chain (discover → map →
extract rules → SME review → document → plan migration → characterise → migrate) and the agents that serve them
carry over unchanged (carried REQ-ORC-007, RE, MIG). Entry points in the console: **Onboard repository** (`sdlc
detect` then an onboarding PR from `sdlc init`), **New change** (request or Jira feature), **Document as-is**,
**Plan migration**, **Upgrade**.

## 16. Porting plan

| From sdlc-harness | To | How |
|-------------------|----|-----|
| `definitions/agents/**` | `definitions/agents/**` | copy; remove Claude Code and Copilot-only fields; keep IDs |
| `definitions/skills/**` (63) | `definitions/skills/**` | copy as is (agentskills.io) |
| `definitions/profiles/*.yaml` | same | copy; drop plugin references |
| `governance/*.yaml` | same | copy; add `strands` bindings; add `build-hosts.yaml` |
| `packages/core` schemas | `sdlc_core` | JSON Schema → Pydantic; validate every fixture's files |
| `packages/cli` state and gate logic | `sdlc_state`, `sdlc_cli`, `sdlc_tools` | port tests first, then code |
| `packages/hooks-runtime` | `sdlc_policy` | port each hook's cases as tool-call cases, then the rule |
| `packages/code-intel-mcp` | `mcp/code-intel` | copy as is |
| `packages/model-tasks-mcp` | `mcp/model-tasks` | copy as is (carried REQ-MDL-006) |
| `evals/**`, `fixtures/**` | same | copy; eval runner rewritten on Strands |
| `docker/**` | `docker/**` | runner image and Compose kept; devcontainer and Copilot setup removed |
| `packages/generator`, `plugins/**`, marketplace | — | not ported |

## 17. Risks and the M01 spike

| ID | Question | Pass when |
|----|----------|-----------|
| S-01 | Does `create_harness` pass `sandbox`, `plugins`, a session manager and our tool lists through unchanged? What value turns memory off? | A built agent shows each setting; no `./.agent` folder appears in the worktree |
| S-02 | Does a plugin's `BeforeToolCallEvent` hook see every tool — built-in, typed and MCP — and does `cancel_tool` stop each? | Denial test for each tool kind |
| S-03 | Do interrupts survive a worker restart with our session settings, and does resuming return the response to the hook? | Kill-and-resume test |
| S-04 | Does `AfterInvocationEvent.resume` re-prompt with our reason, and can we bound it? | Stop-rule tests |
| S-05 | Which Strands model provider works through our LiteLLM gateway with spend tags and `traceparent`? | Gateway shows tags and trace on every call |
| S-06 | Docker sandbox with the runner image: latency per node, file and shell tools in a mounted worktree, no host access | Host canary untouched; container start under 10 s |
| S-07 | Cedar in Python (`strands-agents[cedar]` or `cedarpy`): evaluation time per call | p95 under 20 ms for the full bundle |
| S-08 | Skills from many folders; metadata only up front | Agent loads the right skill on demand |
| S-09 | Streaming events from the agent to SSE without blocking the loop | Events in the console within 2 s |
| S-10 | Version pinning and upgrade cost: diff of two harness releases against our tests | Upgrade playbook written |

Other risks: the Python port of the state engine is large (mitigation: tests first, fixture parity); container
start latency on many small nodes (mitigation: keep a warm pool per squad after M10 if S-06 says so).

## 18. Requirement coverage

| Requirements | Sections |
|--------------|----------|
| REQ-RUN-* | 4, 6, 7, 12, 13 |
| REQ-POL-* | 9 |
| REQ-STA-* | 8 |
| REQ-APR-* | 9.4, 10 |
| REQ-CON-* | 11 |
| Carried ORC, AGT, GOV, SEC | 6–10; `carried/SH-01`, `SH-02`, `SH-10` |
| Carried RE, MIG, DOC | 15; `carried/SH-05`, `SH-06`, `SH-07` |
| Carried MDL, MCP, OBS | 12, 14 |
| Carried QA, DST, SQD, MCP | `carried/SH-11`, `SH-12`, `SH-13`; `plan/build-plan.md` |
