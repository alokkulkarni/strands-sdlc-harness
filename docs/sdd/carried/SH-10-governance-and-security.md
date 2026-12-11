---
title: SDD 10 — Governance and security
status: Carried from sdlc-harness, where it was frozen; here a draft until the M02 freeze
---

> **Carried from sdlc-harness** (commit `21adf8c`). Binding here as adapted by `docs/requirements/carry-over.md` and `docs/sdd/SDD.md`. Parts that depend on Claude Code, GitHub Copilot, plugins, generated files or hooks are superseded by SDD §6–§9 and ADR-0001, ADR-0005, ADR-0006; `harness <command>` reads `sdlc <command>`. Links to diagrams and other files in the text point into sdlc-harness.


# SDD 10 — Governance and security

![Security and trust boundaries](../architecture/png/a10-security-trust.png)

## 1. Profiles (ADR-0011)

| Control | Lite (single team) | Regulated (factory) |
|---------|--------------------|---------------------|
| Spec freeze approval | squad `productOwners` ∪ `techLeads` (single-team: seeded from `approvers.specFreeze`, default repo owner) | same source; named approver ≠ requester |
| Critic, validator, security gates | ✓ | ✓ (stricter security thresholds) |
| Delivery files: `delivery-valid` on the delivery node, images scanned by the security node (SDD 02 §3, D-57) | ✓ | ✓ (same) |
| SME rule confirmation before migration | optional | ✓ |
| Evidence pack | `evidence.json` with core sections + summary in PR | full `evidence.json` incl. approvals and audit refs; `evidence-complete` required check |
| Audit log | local, optional ship | hash-chained, shipped to central store with retention lock |
| Merge (a three-level change, D-48: node, phase and change PRs, SDD 02 §6; a change planned before keeps the earlier policy: lite auto-merge on green, regulated auto-merge after human approval) | every PR merged by `harness merge` after its gates and a person's approving review of its head (the author's "Approved" Comment review counts, owner decision 23); never auto-merged (a multi-repo change: merged in order, SDD 12 §5) | the same, the approver not the requester; branch protection on the base branch (a multi-repo change: every repo's PRs approved, then merged in order) |
| Production release | environment reviewer | named approver; change record reference |
| Model register review dates | advisory | blocking |
| Cross-squad approval and feature acceptance (SDD 12) | ✓ | ✓ |
| MCP registry review dates (SDD 13) | advisory | blocking |
| GitHub enforcement (§8) | GitHub or harness fallback | GitHub only |
| Critic model diversity (Copilot) | — | recommended |
| Model access bypassing the gateway (`models.access: claude-subscription` / `anthropic-api`, D-29; `bedrock`, D-42) | allowed for personal testing; recorded in evidence | rejected |
| Full prompt and response text in the trace (`trace.content: local`, §9.4, ADR-0017) | opt-in, on the person's machine only, retention `trace.retentionDays` (default 14) | rejected (config validation) |

`.harness/config.yaml` `profile` selects the profile and is its only source (plan, evidence and run
records copy it); the `sdlc-governance` plugin adds the
regulated hooks, skills and `/attest` command. Business view:
[b03 governance and model risk](../business/png/b03-governance-model-risk.png).

## 2. Evidence pack (REQ-GOV-003)

`evidence.json` (schema: [`evidence-pack.schema.json`](../../packages/core/schemas/evidence-pack.schema.json)):

- change ID, profile, PR, branch, `requestedBy`;
- red/green results per acceptance criterion (`tddCommits`): the red commit with its failing test
  report, then the green commit with its passing report;
- spec freeze record (hashes, approver) — `null` when the plan has no phase-2 node (docs-only
  brownfield, nightly reverse-engineering docs PRs);
- plan summary: nodes, agents, executors, attempts;
- gate verdicts (critic, validator, security, citations, characterisation-green, equivalence);
- test results (unit, integration, contract, e2e, characterisation) and coverage;
- security results (SAST, SCA, secrets, IaC, container) and SBOM (CycloneDX);
- `attachments[]` added with `harness evidence attach`, which copies the file into
  `.harness/changes/<change-id>/evidence/<kind>/` and records it: recipe logs, equivalence diffs,
  parallel-run plans, scan reports, SBOMs, deploy records, the solution architecture's PDF and DOCX
  (`harness docs render`, D-44 (13)), the delivery report (`delivery-report`, written only by `harness delivery
  verify`, D-57), other;
- model usage per node: alias, binding, provider, model ID, tokens, cost, read from the change's run records with
  each figure's source (§9.2; until D-46 nothing wrote them, so `models[]` was empty and `costUsd` absent); `modelAccess`
  (gateway, Bedrock OIDC, or a lite-only bypass: `claude-subscription` / `anthropic-api`, D-29; `bedrock`, D-42);
- the trace summary (`trace`, REQ-OBS-005, §9.6): trace ID, counts, tokens, cost and durations per phase, the
  outcome, and what each route left unavailable;
- `enforcement`: `github` or `harness-fallback` (§8);
- harness, plugin, runner image and tool versions;
- human approvals (who, when, what).

**Lite** requires the core sections: change ID, profile, PR, spec freeze (or `null`), plan, verdicts,
tests, security, models, versions, approvals (may be empty), `enforcement` and `trace`. **Regulated** also
requires `auditRefs`, `tddCommits` and at least one approval; `evidence-complete` checks this.

## 3. Audit log (REQ-GOV-004)

- `audit-log` hook writes one record per completed tool call (`PostToolUse`), subagent start and stop and gate
  verdict (the `harness gate record` call, marked with its node and gate); from D-46 also one per failed tool call
  (`PostToolUseFailure`), and the hook runner writes one per guard denial on `PreToolUse` and per held stop
  (§9.2). Until D-46 a denied or failed call left no record.
- One chain per agent run, `.harness/audit/<squadSessionId>/<agentRunId>.jsonl` (a main session's is
  `main-<session_id>`) in the main checkout, git-ignored until shipped (D-38). A record is `{seq, at,
  event, platform, tool, agent, agentPlugin, agentRunId, parentAgentRunId, squadSessionId, changeId,
  gateVerdict, inputHash, prevHash, hash}`, plus D-46's optional trace fields (§9.2); the tool input is hashed, never
  stored, except a read tool's pointer (§9.4, ADR-0017).
- Each record holds `prevHash`; `harness audit verify` checks the chain. The chain has no key: a file
  rewritten whole, a tail cut off or a file deleted passes verify until the log ships (residual). A Copilot run has
  no start record (its first tool call names it), and Copilot's `postToolUseFailure` payload has no duration or
  tool-use ID (residuals, D-38, D-46).
- Shipping: OpenTelemetry → collector → object storage with retention lock (Q-03).
- Gateway request logs join on the trace ID (`trace:<traceId>` tag), `changeId` and the squad session;
  on `nodeId` only in node sessions (`node:<id>` tag, §9.3), as no node tag is sent otherwise (DEV-094).

## 4. Model risk (REQ-GOV-007)

Lifecycle: **propose → evaluate → approve → register → monitor → review/retire.**

- Proposal is a PR to `governance/models.yaml`.
- Evaluation runs the eval suites for every agent role bound to the alias.
- Approval records approver, date, scores, data classifications, review date. The approver is one of the platform
  approvers (`approvers` in `governance/mcp-registry.yaml`, read from the base; D-43), never the PR's author, and
  their latest decisive review of the PR's head is APPROVED (the rules of M13's `approvalProblems`, as for MCP
  entries; `harness models policy` with `--pr <n>` or the `pull_request` event's number, and a pull-request run
  without either refuses). A review submitted after the check ran needs the check re-run. A repository with a single
  owner therefore cannot pass a model or MCP approval, in either profile, until a second approver exists; this is
  deliberate (D-43). With no `approvers`
  named, no register change passes, in either profile; the refusal says how to name them.
- Monitoring: gateway metrics (error rate, cost, latency), gate failure rates per
  model, critic `changes-required` rate per author model.
- Review before `reviewBy`; otherwise the CI check blocks harness changes.
- Retirement: kill switch at the gateway, alias rebound via PR.

## 5. Separation of duties (REQ-GOV-006)

- Authors and reviewers never share an agent run. A review verdict records `reviewer.session` and
  `authors[]` — the sessions of every author in the reviewed range (each
  `{squadSessionId, changeId, agent, agentRunId}`, D-27); `harness gate verify` requires the same
  change, and a reviewer agent and `agentRunId` different from every author's (SDD 02 §5).
- A gate an agent records on its own node (a gate in its own `gates.produces`) is an
  **attestation**: `reviewer.kind: tool` with the check's report, re-checked mechanically by
  `harness gate verify` (for example the red commit fails, `harness docs validate` passes) rather
  than by comparing sessions.
- Reviewers have no edit tools; they write only through `harness gate record`, `harness trace build
  --out`, `harness conformance build` (validator) and `harness evidence attach`. The orchestrator may run
  `harness evidence attach --kind test-report|scan-report` (its `bashAllow`) only for a report a person ran outside
  every agent's worktree, or one no agent can reach — a file git ignores in its checkout — with `--node` and a
  description of who ran it, where and on which commit; never instead of a QA agent or reviewer that can attach its own
  (D-47, owner decision 116). An agent may run `harness gate record --gate X` only if X is
  in its own `gates.produces` (the orchestrator also for `clarified` and `--human`), and only the
  orchestrator may run `harness merge` (`bash-allowlist` hook).
- `feature-acceptance` is the product owner's decision about their own feature, so it is exempt
  from approver ≠ requester; spec freeze, PR approval and production release are not. In the
  regulated profile `intent-accepted` needs an approver who is not the intent PR's author, and
  `conformance-accepted` (when a requirement is not `met`) needs a product owner and a tech lead, two
  different people, neither the requester; in the lite profile a product owner may accept their own
  intent or their change's divergences (SDD 02 §13).
- In the regulated profile, GitHub rules prevent the requester approving their own PR
  (the Copilot cloud agent already enforces this for its PRs).
- Every PR of a three-level change — node, phase and change (D-48, SDD 02 §6) — merges only after a person's
  approving review of its head commit, in every profile: by the squad's `techLeads` or `productOwners` (the regulated
  change PR: `pr-approval`'s approvers; a phase PR that carries a human gate: also that gate's approver), read from
  the base branch, never the requester in the regulated profile. No agent approves (`deny-agent-approval`), and only
  the orchestrator merges, through `harness merge` (`bash-allowlist`).
- A change cannot choose who approves it (D-35): approver lists (the squad's `gateOwners` and the platform's
  release approvers) are read from the base branch, never from the change branch, and the requester from the
  feature record written on `harness-state` when the change was planned. Squad files and `platform.yaml` change
  only by PR, approved by owners read from the base branch: a squad's tech leads for its own file, the platform's
  release approvers for a new or deleted squad, `platform.yaml` and CODEOWNERS (overlapping paths, CODEOWNERS
  changes and the regulated fallback: SDD 12 §9, D-39).

## 6. Threat model (summary)

| Threat | Control |
|--------|---------|
| Prompt injection via repo content, issues, web pages | Untrusted-input policy in every prompt; tool allowlists; `bash-allowlist` hook; injection fixtures in tests (REQ-SEC-006) |
| Malicious PR from a fork triggering headless runs | Workflows skip forks and actors without write access (REQ-SEC-002); `claude -p` without `--bare` would run repo hooks and MCP servers without a trust prompt, so untrusted code never reaches it |
| Secret leakage | `deny-secrets` hook, gitleaks in CI, secrets only at runtime, gateway redaction |
| Over-privileged agents | Least-privilege tools; MCP tool allowlists; Copilot cloud-agent MCP `tools` allowlist |
| Supply chain (plugins, images, tools) | Strict marketplace allowlist; signed images; pinned versions; SBOM of the harness itself |
| Data exfiltration through egress | Egress proxy allowlist; Copilot cloud-agent firewall (note: does not cover MCP servers or setup steps) |
| Production impact | No prod credentials in agent environments; prod deploys via protected environments only |
| Model misuse / drift | Model register, evals, monitoring, kill switch |
| Long-lived tokens | OIDC and GitHub App tokens; the Copilot cloud-agent API needs a user token — stored as an org secret with minimal scope and rotated |
| Stolen, replayed or mis-addressed sign-in and job tokens at the exchange (ADR-0016) | Device flow run by the exchange itself (the GitHub token never leaves it); single-use poll handles; OIDC `aud` = the exchange, `iss`, signature, lifetime, repository, ref, workflow and event checked, `jti` once; keys of 12 h (person) and one node session, at most 6 h (node; SDD 13 §6); `ref_protected`; assertions only for the wrappers' audiences; no workflow holds an admin key. Residuals: a copied key or assertion works until it expires; device-code phishing of a person; the role a job asks for is not bound to the job; the exchange's admin key is as strong as the master key; in Host mode a person's Atlassian token lets an agent's shell write to Jira without the gateway, unlogged |
| MCP tool poisoning or silent tool changes | Tool snapshots in the registry; the gateway refuses new tools; the nightly drift job removes changed tools until reviewed; description lint for internal servers (SDD 13 §8) |
| Confused deputy through MCP (agent uses broad identity) | Default-deny access policy; squad scopes; read-only non-prod roles; `SourceIdentity` and run records name the person or squad (SDD 13) |
| Interference between squads | Footprints, overlap rules and `cross-squad-approval` (SDD 12 §5); squads cannot widen MCP scope; CI recomputes overlaps from diffs |
| Agent forging a person's decision (it acts with their identity) | Human verdicts only from PR reviews, environment approvals and Jira transitions not created through the gateway (SDD 12 §3; in the regulated profile Jira transitions are never verdicts, D-41); in every agent session `deny-agent-approval` denies writing a PR review, and `deny-direct-merge` an environment approval or a change to branch or environment protection (SDD 03 §6); `spec-integrity` keeps `verdicts/**` harness-only and `deny-default-branch` the state branch, where the requester is recorded, in every session (D-35, D-37). Residual: a review or approval made with the person's credentials by means the hooks do not read looks like their own (SDD 03 §6) |

## 7. Credentials inventory

| Credential | Used by | Type |
|------------|---------|------|
| Gateway virtual key | Claude Code, Copilot BYOK, `model-tasks` | short-lived per developer / per CI run |
| AWS access | CI deploys, Bedrock in CI | OIDC role per environment |
| GitHub App installation token | CI multi-repo (`harness-run.yml` in the coordination repo: contents and pull requests write, actions write, checks and statuses read on the change's repos), marketplace fetch | per job, scoped to the repos the job needs |
| Read-only GitHub App installation token | `harness-gates.yml` jobs that verify a multi-repo change or a release including one, in every repo of the platform: contents and pull requests read on every repo of the platform (a separate App: the PR's own workflow can read its key) | per job; not for forks |
| Copilot cloud-agent dispatch token | `harness-dispatch-copilot.yml` | user token (documented exception) |
| `ANTHROPIC_API_KEY` | `models.access: anthropic-api` | Actions secret; lite only, personal testing (D-29); never regulated |
| `CLAUDE_CODE_OAUTH_TOKEN` | `models.access: claude-subscription` | from `claude setup-token`; lite only, personal testing (D-29); never regulated |
| Person's own AWS credentials | `models.access: bedrock` (Host-mode Claude Code sessions) | from the person's own session (AWS profile, IAM Identity Center, `aws login`, or a Bedrock API key, short-term recommended; a Bedrock-only identity recommended, as the session's tools inherit them: advisory); never stored by the harness or in the repository; lite only, personal testing (D-42); never regulated, never CI or the runner image |
| Per-person gateway key | interactive sessions | short-lived LiteLLM virtual key (12 h), minted by the exchange after `harness login`'s GitHub OAuth device flow (SDD 13 §6) |
| Squad gateway key | headless runs | minted per node session by the exchange from the job's GitHub OIDC token (at most `plan.maxNodeMinutes` + 15 minutes, never over 6 h; SDD 13 §6); fallback until the exchange is deployed: a rotated per-squad Actions secret (D-43 B3) |
| Identity assertion | `harness login` session env file; sent as `x-harness-identity` to gateway-hosted MCP servers | RS256 JWT signed by the exchange, the key's lifetime, audiences the wrappers only (SDD 13 §6); none for the Copilot cloud agent's static key or the B3 secret |
| Exchange admin key | the exchange only | LiteLLM virtual key of a `proxy_admin` user with `allowed_routes` limited to `/key/generate`, `/key/info`, `/team/list`, `/v1/mcp/server` (they stop mistakes, not an attacker: it can mint any key, so it is as strong as the master key); 30 days, minted and rotated by `docker/selfhost/bootstrap.sh` on the gateway host, a 0600 file there; the master key stays in the host's 0600 files for the bootstrap only (ADR-0016) |
| Exchange signing key | the exchange only | RSA key (RS256, as Entra's federation requires) in a 0600 file on the gateway host, made by the bootstrap; rotated with the admin key, the previous public key kept in the JWKS until the last assertion it signed expires |
| Gateway and exchange database passwords (`POSTGRES_PASSWORD`, `HARNESS_EXCHANGE_DB_PASSWORD`) | LiteLLM (`DATABASE_URL`, role `litellm` on `gateway-db`), the exchange (its own role and database there) and `exchange-db-init` (both: the superuser's as `PGPASSWORD`, to create the exchange's role) | random per stack, generated where the stack runs and given to the services through their environment, never in a repository, a workflow or a log: locally by `harness up` (the exchange's once `harness up` wires the exchange, DEV-144); on the gateway host by `docker/selfhost/bootstrap.sh` into `gateway.env` (0600; the exchange's with the B7 build); `exchange-db-init` takes the exchange's through psql `\getenv`, never argv; not rotated (X1's question 8, D-44 (11)) |
| GitHub OAuth App (device flow) | the exchange's sign-in | client ID only (public; the device flow needs no client secret); no scopes requested; the person's GitHub token is used once for `GET /user` and discarded |
| MCP drift upstream read tokens (`HARNESS_MCP_GITHUB_TOKEN`, `HARNESS_MCP_ATLASSIAN_TOKEN`, `HARNESS_MCP_FIGMA_TOKEN`) | `mcp-governance.yml` drift job in the platform repo (lists live tools) | Actions secrets in the `mcp-drift` environment, `main` only; read access only, rotated (DEV-043) |
| MCP image signatures | the image workflow of each `mcp-<name>` repo; checked by `harness mcp validate --verify` | `cosign` keyless: the job's GitHub OIDC identity, no stored key; the identities allowed are the registry's `imageSigners` (SDD 13 §2) |
| Squad gateway key for the Copilot cloud agent | cloud-agent MCP config | static `COPILOT_MCP_` repo secret, rotated; documented exception |
| Atlassian OAuth (person) / service account (squad) | `atlassian` MCP via the gateway | held by the gateway where S-8 confirms, otherwise the client's OS keychain (D-43 B4), in CI the squad service account's token as an Actions secret (`HARNESS_ATLASSIAN_SERVICE_TOKEN`, rotated; read by the CLI as `HARNESS_JIRA_UPSTREAM_TOKEN`); never in model context, never stored by the exchange it passes through |
| AWS squad role (`squad-<id>-agent-read`) | `aws` MCP via the gateway | role session with `SourceIdentity` (`AssumeRoleWithWebIdentity` with a 5-minute token from the exchange; the role trusts only the exchange's issuer), taken by `mcp-aws` after it verifies the identity assertion (SDD 13 §6) |
| Azure on-behalf-of (person) / workload identity (squad) | `azure` MCP via the gateway | federated, no secrets: the person's own Entra token for on-behalf-of; the squad's app federated with the exchange as issuer (SDD 13 §6) |
| Figma (person), Snyk (person or org service token) | MCP servers | person OAuth via the gateway; Snyk token as CI secret |
| Jira → intake relay token (optional) | relay calling `workflow_dispatch` | `actions:write` only on the platform repo; documented exception (SDD 12 §3) |
| Store credentials (TestFlight, Play) | release environment only | environment secrets |
| The person's GitHub login with the `workflow` scope | pushing the delivery node's `.github/workflows/` file and merging the PRs that carry it (D-57; GitHub refuses a workflow change from a credential without it, and `GITHUB_TOKEN` cannot make one; M22 confirms the merge case by a spike) | the person's own `gh` login in Host mode (`gh auth refresh -s workflow`); never stored by the harness |

## 8. GitHub capability fallback (REQ-GOV-008, D-20)

GitHub enforces two controls only on some plans and repo types (C-08): branch protection
with required checks (private repos need Pro, Team or Enterprise) and environment protection
rules such as required reviewers (private repos need Enterprise). Public repos get both on
every plan.

`harness init` runs `harness github detect` and sets `github.enforcement` in
`.harness/config.yaml`:

| Control | `enforcement: github` | `enforcement: harness-fallback` |
|---------|-----------------------|---------------------------------|
| Merge only when gates pass | Branch protection + required check `harness gate verify` (with its `branching` check, D-48); on the platform repository's default branch, branches must be up to date before merging (an MCP or model register approval judged at the head holds at merge only then, SDD 13 §2) | Agents can merge only via `harness merge`, which runs `harness gate verify` first; `gh pr merge` is in no agent's allowlist and the `deny-direct-merge` hook blocks it, and merge or deployment-approval calls through `gh api`, as a second layer; API commits, ref moves and branch-protection, ruleset and environment writes are denied too (SDD 03 §6) |
| PR approval (regulated) | Required reviews in branch protection | n/a — regulated refuses fallback |
| Production approval | Required reviewers (release approvers) on the `prod` environment approve the prod job | The prod job's first step runs `harness gate verify --release <version> --gate prod-release-approval`; the approval is an approving review on the release PR (opened by the release-manager right after the cut) by a listed release approver (≠ requester in regulated, which refuses fallback anyway); comments do not count. Before M16 the release PR with that review is the release record (SDD 02 §6) |
| Evidence | Records `enforcement: github` | Records `enforcement: harness-fallback` |
| Phase and change branches (D-48) | Not branch-protected: the CLI pushes the change's state commits to the change branch and cuts phase branches. `harness merge` merges node and phase PRs only after their gates and a person's approval, the hooks hold agents to their own node branch, and the required check on the change PR runs the `branching` check, so a phase or node PR merged another way fails the change (SDD 02 §6) | The same; `harness merge` runs the verify of each level itself, and no GitHub check is required on a node or phase PR |

**Drift (D-54).** `harness doctor` (a step), `harness init` on an onboarded repository (warnings), `harness gate verify`
of a change (not with `--gate` or `--release`; warnings in lite, failures in regulated) and, in regulated, `harness
merge` (failures) compare the `github` block with what GitHub enforces, through read-level calls a PR check's token can make: under
`enforcement: github`, branch protection and a required status check on the integration branch and each branch
`git.protectedBranches` names (a pattern, or a branch other than the integration branch not on GitHub, is a note), and
in regulated a required approving review where it can be read (a ruleset, or classic protection with admin access;
otherwise a note); whether any check can report on a PR into the integration branch, against `github.checks` (SDD 02
§6); and the repository's auto-merge setting (off under `enforcement: github`, or on while the integration branch
requires no check). Each mismatch names its fix; what was not compared (a pattern, an unreadable approval rule) is a
note, which doctor prints and gate verify gives in `--json` only. A read that fails is unknown, never a match: a failure in regulated,
a warning in lite; a plan without rulesets (403 "Upgrade") has none. An origin that is not a github.com URL is a
warning, not compared. Limits: workflow triggers are not parsed (any workflow file counts), and a CI service that
reports statuses without a workflow file or a required check is not seen: such a repository requires its check in
branch protection.

**A merged change's post-merge branch (D-56).** `harness gate verify` on a change's `docs/…` branch (SDD 02 §6, "Nodes
after the merge") first proves the merge's anchor from the index entry and GitHub (any doubt fails it, with the
reason), then checks the post-merge nodes as any others and the merged nodes against the anchor only: the branch
changes nothing of theirs.

**Limit:** the fallback constrains agents and workflows, not people. Anyone with write access
can still merge in the GitHub UI. That is acceptable for testing and the lite profile; the
**regulated profile accepts only `enforcement: github`** and `harness gate verify` fails otherwise.

Recommended test setup (D-18): a free organisation, public sample/product repos (full GitHub
enforcement at no cost), and the harness repo private if preferred.

## 9. Trace and observability (REQ-OBS-001…005, D-46, ADR-0017)

One trace per change links what the owner listed: the user request, the agent plan, model versions, prompts,
retrieved sources, policy decisions, tool calls, identities, latency, tokens and cost, errors and the final outcome.
The trace lives in the records the harness already keeps (ADR-0017): the hash-chained audit records (§3), the
committed run records (SDD 02 §2), the plan, verdicts and evidence, joined with the gateway's spend log and the
clients' own OpenTelemetry. "Today" below is the code at `f21800b9`.

### 9.1 Traceability table

Routes: **GW** the gateway (`models.access: gateway`, `bedrock-oidc` through it); **Sub** a Claude subscription and
**Key** an Anthropic API key (D-29); **BR** direct Bedrock with the person's own credentials (D-42); **Cop** Copilot CLI
and IDE; **Cloud** the Copilot cloud agent (C-02). Sub, Key and BR share a column because the same client, Claude
Code, runs on each and gives the same fields. ✓ recorded; ◐ partly (the note says what); ✗ not available (the
trace records it as unavailable with the route, §9.2). Files the CLI writes (plan, verdicts, run records, evidence)
exist on every route; hook records exist where the hooks run (SDD 03 §2: Claude Code; Copilot CLI's plugin hooks;
VS Code's preview; the cloud agent's `.github/hooks`).

| Element | Held today | Join key | New (D-46) | GW | Sub / Key / BR | Cop | Cloud |
|---------|------------|----------|------------|----|----------------|-----|-------|
| User request | `feature.json` (Jira key, requester, description snapshot), `intent.md`, `clarifications.md`, `requirements.md`; chat prompts not recorded | `changeId` | The change span names those files by path and SHA-256; chat text only with the local opt-in (§9.4) | ✓ | ✓ (chat text: opt-in, from the session transcript) | ✓ (chat text: opt-in, Copilot's file exporter) | ✓ files; the dispatch issue body is the request |
| Agent plan | `plan.json` (nodes, agents, attempts, claims), `plan.md`, `plan/<node-id>.md` | `changeId`, `nodeId` | `trace.traceId` in `plan.json`; phase and node-run spans; one run record per node run | ✓ | ✓ | ✓ | ✓ |
| Model versions | The register binding per alias (`governance/models.yaml`) and the generated agent's `model:`; the gateway's spend row (`model`, `model_group`); evidence `models[]` specified but always empty | `agentRunId` → alias → binding; spend rows by trace tag | Each agent run's models (Claude Code's `Agent` response: `resolvedModel`, the model it started on, and `modelsUsed` when it switched; on the parent's `PostToolUse` record) in the run record and evidence `models[]`; the client's version | ✓ per call and per agent run | ◐ per agent run (a background agent: unavailable); per request only with the client's OpenTelemetry (`claude_code.api_request` `model`) | ◐ with Copilot's OpenTelemetry (`gen_ai.response.model`), else the register binding | ◐ the model chosen at dispatch, from the issue (C-02) |
| Prompts | Agent definitions and the generated plugins; the `Agent` call's input hashed (`inputHash`) | agent, plugin version | The agent run's first record: definition ID, plugin version, SHA-256 of the generated agent file; the task prompt is the `Agent` call's `inputHash`; text only with the opt-in | ✓ | ✓ | ✓ | ◐ SHA-256 of the `.github/agents` file at dispatch |
| Retrieved sources | Read, Grep, Glob, WebFetch and MCP calls recorded with the input hashed only (the path is lost) | `agentRunId`, tool-use ID | A pointer and a SHA-256 per read (§9.4): file path, commit, line range; Jira key; MCP server, tool, resource ID; URL without query | ✓; MCP calls also in the gateway's logs | ✓ | ◐ where the hooks run | ◐ where `.github/hooks` runs |
| Policy decisions | Hook spans carry `harness.decision` (OTLP only), no record of a denial; gate verdicts (`verdicts/`, `gateVerdict` records); gateway refusals (MCP 403, budget, kill switch) in the gateway's logs; `paused-budget` | `agentRunId`, `nodeId`, gate | A record per guard denial on `PreToolUse` and per held stop (hook ID and decision, never the reason; an allowed call is the call's own record); a record per CLI refusal (`.harness/audit/cli/`); gateway failure rows joined by trace tag | ✓ | ◐ hooks and CLI only (there is no gateway) | ◐ hooks and CLI | ◐ `.github/hooks` and the gates workflow |
| Tool calls | `PostToolUse` records (tool, `inputHash`, `at`) | `agentRunId`, `seq` | Tool-use ID, duration, a `PostToolUseFailure` record per failed call, a span per call | ✓ | ✓ | ◐ `postToolUseFailure` gives the error; no duration or tool-use ID | ◐ |
| Identities | Requester (`feature.json` `requestedBy`), squad session, agent, agent run (audit), reviewer and authors (verdicts), approvals (GitHub reviews), the key's user and team (spend row) | `squadSessionId`, `agentRunId`, login | The change span records the requester; each run record the acting identity (the person's GitHub login or the squad's service identity, read as D-41 (2) reads a requester), never a token | ✓ incl. key owner and team | ◐ no gateway identity; the client's export may carry its own account attributes | ◐ | ◐ the dispatching identity and the bot |
| Latency | Audit `at` only; CLI and hook span durations (OTLP only); the spend row's `request_duration_ms`, `completionStartTime` | span IDs | Tool duration (payload `duration_ms`, where given), agent-run duration (start → stop; `Agent` response `totalDurationMs`), node-run and phase durations in run records | ✓ per request | ◐ per request only with the client's OpenTelemetry (`duration_ms`); headless session totals | ◐ span times with Copilot's OpenTelemetry | ◐ node duration from the issue and PR times |
| Tokens and cost | `plan.spentUsd` from the gateway's spend by change tag; evidence `models[]` and `costUsd` unwritten; `runs/` unwritten; eval `costUsd` | trace tag, session, `agentRunId` | The gateway's tokens and cost by trace tag, per node in node sessions (`node:<id>`), per agent run where it records Claude Code's agent header; the client's own per-request events grouped per agent; a headless session's totals from `claude -p`'s result (`total_cost_usd`, a client-side estimate); the run record's figures with their source; evidence filled. The `Agent` response's `usage` covers only the subagent's final request and is not used | ✓ cost and tokens per call (`gateway`) | ◐ tokens and cost (`client-estimate`) per request with the client's OpenTelemetry, per headless session from its result; otherwise unavailable | ◐ tokens with Copilot's OpenTelemetry; no monetary cost (`github.copilot.cost` and `github.copilot.nano_aiu` recorded as given) | ✗ (GitHub billing only) |
| Errors | Node `failed` and attempts; CLI span exit code; hook span status; failed tool calls and model API errors unrecorded | `agentRunId`, `nodeId` | `PostToolUseFailure` records (error class, SHA-256 of the text); API errors in run records (gateway failure rows; the client's `api_error` event; the headless result's error fields, checked in M17b); CLI failures and refusals recorded with exit code | ✓ | ◐ API errors with the client's OpenTelemetry or in a headless result | ◐ | ◐ the issue and workflow logs |
| Final outcome | Verdicts, `conformance.json`, plan status, the index entry (`merged`), the PR on GitHub, `releases/<id>.json`, deploy records | `changeId`, PR number, release ID | An outcome span; `harness audit trace` reads the PR's state at call time; evidence `trace.outcome` | ✓ | ✓ | ✓ | ✓ |

### 9.2 Records

**Trace ID.** `harness plan create`, `feature start` and `feature intake` mint the trace ID (16 random bytes, 32
lowercase hex, never all zero) and write `trace: {traceId}` in `plan.json` (a public schema change, approved with
D-46); a rebuild of the plan keeps it. `harness intent new` writes `traceId` in the intent's frontmatter (an
`artifact-frontmatter` schema change, approved with D-46), so the accepted hash covers it, and `plan create
--from-intent` takes it, or mints one for an intent written before D-46. A plan without one (created before D-46) gets one at
its next CLI write, recorded once.

**Spans.** Kinds and the IDs they hash: `change` (change ID, the root) → `phase` (`0`…`8`, `B1`…`B7`) → `node-run`
(node ID and run ID) or `session` (an orchestrator session `harness run` starts: its squad session ID; parent the
change) → `agent-run` (agent run ID; parent the node run it belongs to, else the session) → `tool` (tool-use ID, or
the record's chain and `seq` where the payload has none) and `verdict` (node and gate). Each span ID is the first 16 hex
of SHA-256 over `<traceId>|<kind>|<id>`, so every machine and process computes the same IDs. Model calls are not
harness spans: they join as the gateway's LiteLLM spans and spend rows (by the trace tag) or the client's own events
(by resource attributes), and are otherwise unavailable. Hook and CLI spans are exported as today; `plan complete` and
`plan release` export the node-run span (start and end from the run record) and, when they finish a phase's last node,
the phase span; `harness merge` exports the change span; `harness audit trace` rebuilds the whole tree from the
records. The hooks and the CLI read the trace ID from the change's `plan.json`, which they already resolve from the
branch (worktrees: SDD 02 §2; in another repo of a multi-repo change, from the coordination checkout that
`HARNESS_COORDINATION_ROOT` names, SDD 02 §9). An environment `TRACEPARENT` only names the parent span, and one whose
trace ID differs from the plan's is ignored and counted (`traceparentMismatches` in the run record); a Copilot
payload's own `traceparent` (which hook spans take as their parent today) becomes a span link. Outside a change,
spans keep their own trace as today.

**Audit record fields (added, all optional).** `traceId`, `spanId`, `parentSpanId`, `toolUseId`; `decision`
(`{hook, verdict: deny | hold}`); `durationMs`; `error` (`{class, sha256}`); `source` (§9.4); `agentDef`
(`{id, plugin, version, sha256}`, on an agent run's first record); `models` (`resolvedModel` and `modelsUsed`) and
`agentDurationMs` on a Claude Code `Agent` call's `PostToolUse` record, from its response (fields per
https://code.claude.com/docs/en/hooks, checked against the pinned CLI in M17a; a background agent's response has none,
so they are unavailable); `unavailable` (the fields the payload did not carry). Events add `PreToolUse` (written by the
hook runner after the guards decide, one record per denial, naming the denying hook; an allowed call is recorded by
its own `PostToolUse` or `PostToolUseFailure`; best effort, never blocking, a failed write counted in the run's next
record) and `PostToolUseFailure` (Claude Code; Copilot's `postToolUseFailure`). The chain rules are unchanged and `harness audit verify`
checks the new records. The CLI's own chains (`.harness/audit/cli/`) gain one record per command an agent ran that
refused or failed: the command path, the exit code, the trace, change and node IDs, no arguments.

**Run records.** `runs/<run-id>.json` (schema `run-record`, SDD 02 §2; version 2, one record per node run instead of
one agent run, a public schema change approved with D-46; nothing wrote version 1) is written by
`harness plan complete <node> --run-id <run>` and `harness plan release`, and for a lease that expired by the next
`plan claim` of the node (status `expired`): trace and span IDs, node, run ID, attempt, executor, squad session, the
identity fields SDD 13 §6 names (`requestedBy`, `actingIdentity`, `mode`), start, end, duration, status; its agent runs, each with agent, agent run ID, model,
tokens, duration, tool calls, denials and errors; the totals; cost with its source (`gateway`, `client-estimate`,
`session` when only a session total exists, `unavailable`); and `unavailable[]` with the route. An agent run belongs
to a node when it ran in that node's session (`HARNESS_RUN_NODE`), else when it ran a `harness` command naming the
node (`--node` of any command, `plan claim|complete|release|heartbeat <node>`, `gate record --node`, `evidence attach
--node`), else when it is a run of the node's agent started inside the node's claim (until the run records, from the
node's first claim commit on its branch; a node never claimed there: any run of its agent); otherwise it is listed as
unattributed and counted. The `agent-session` hook records rule 2 for any `harness` line and, around each Bash call,
the commits a run's line made (D-47, SDD 03 §6); a review's authors are the attributed runs whose recorded commits fall
in the reviewed range and change the node's outputs (SDD 02 §5), and the run records take both records over (M17a). Run records are
committed with the change; `spec-integrity` protects `runs/**` in every session, as it protects `verdicts/**`.

### 9.3 Joins with the gateway and the clients

- **Gateway.** `harness run` adds `trace:<traceId>` to `HARNESS_GATEWAY_TAGS` (and `node:<id>` in a node session),
  so every spend row carries them (`request_tags`). The harness sends tags only in the `x-litellm-tags` header (a body
  `tags` list would replace it); `model-tasks` sends the same list and a `traceparent` naming the calling agent run.
  With an OTLP endpoint configured, `gateway-config` renders LiteLLM's OpenTelemetry callback (`callbacks: ["otel"]`)
  with `turn_off_message_logging: true`, and `store_prompts_in_spend_logs` is set only for SDD 04 §4's regulated
  retention, never for the trace; LiteLLM v1.104.3 joins an inbound `traceparent` to its span. `harness up` gives the
  gateway container the collector's endpoint. Cost per agent run comes from the spend
  rows where they record Claude Code's per-subagent header (checked in M17b, as DEV-093 found
  `extra_spend_tag_headers` recorded nothing), else per session (`source: session`).
- **Claude Code.** With an OTLP endpoint configured, `harness run` starts each session with
  `CLAUDE_CODE_ENABLE_TELEMETRY=1`, the logs and metrics exporters on that endpoint, `OTEL_RESOURCE_ATTRIBUTES` holding
  `harness.trace_id`, `harness.change_id`, `harness.squad_session_id` and, in a node session, `harness.node_id`, and
  every content variable off (`OTEL_LOG_USER_PROMPTS`, `OTEL_LOG_TOOL_DETAILS`, `OTEL_LOG_ASSISTANT_RESPONSES`,
  `OTEL_LOG_RAW_API_BODIES`, `OTEL_LOG_TOOL_CONTENT`), through the session's environment. Claude Code also reads these
  variables from the person's user settings and from managed settings (not from repository settings), and a settings
  value outranks the environment: the managed-settings templates (SDD 09 §5, REQ-DST-005) pin all five off, and
  `harness run` reads `~/.claude/settings.json` and refuses to turn on the export while it turns any of them on, saying
  how to fix it (an organisation's own managed settings are its choice: residual). Its `claude_code.api_request` events
  give model, tokens, cost (a client-side estimate) and duration per request, and `api_error` the errors
  (`status_code`, `duration_ms`), on every provider route; `harness audit trace` groups them per agent by the events'
  agent attributes within the node run. Beta tracing (`CLAUDE_CODE_ENHANCED_TELEMETRY_BETA`) is not enabled, so Claude
  Code neither reads `TRACEPARENT` nor sends a `traceparent` header: its events join by the resource attributes and its
  gateway calls by the trace tag. `harness run` records a headless session's result message (cost, usage, turns,
  duration, error) in the run record (field names checked against the pinned CLI in M17b).
- **Copilot CLI.** `harness run --executor copilot-cli` sets `COPILOT_OTEL_ENABLED=true`,
  `OTEL_EXPORTER_OTLP_ENDPOINT` and `OTEL_RESOURCE_ATTRIBUTES` (as for Claude Code) when an endpoint is configured,
  content capture off; its `chat` spans give model and tokens and no monetary cost (`github.copilot.cost` and
  `github.copilot.nano_aiu` are recorded as given). Copilot in the IDE is the person's own setting (advisory). The
  cloud agent exports nothing per request (C-02).
- **Without an endpoint** nothing is exported; the audit records, run records and headless results still hold what
  the route gives, and the rest is marked unavailable.

### 9.4 Content policy (ADR-0017)

Records hold hashes, sizes and pointers, never content (owner decision 102). A **prompt** is `agentDef` plus the task
prompt's `inputHash`. A **retrieved source** (`source`) is `{kind: file | jira | mcp | url, path, commit, lines, key,
server, tool, resourceId, url, bytes, sha256}`, the SHA-256 always of what the tool returned: for `Read`, the
repository-relative path, the checkout's `HEAD`, the line range asked for and the hash of the lines read; for Grep and
Glob the path scope and the hash of the response; for an MCP read, the server, the tool, the resource ID its known scope parameter names (a Jira key, a
repository) and the SHA-256 of the response; for WebFetch, the URL's origin and path, never its query, and the
SHA-256 of the response. Every pointer field is checked with `deny-secrets`' patterns before it is written; a field
that matches (a webhook or capability URL path, a file name holding a key) is replaced by its SHA-256 and counted. Bash
command lines and every write tool's input stay hash-only. An **identity** is a login or an ID, never a token; no
record holds a token or content an agent could read (REQ-MCP-005). Guard decisions and spans carry no reason text and
no tool input (the rule the hook spans follow since M07, frozen here). The clients' and the gateway's content options
stay off (§9.3).

**Opt-in.** `trace.content: local` in `.harness/config.yaml` copies each session's transcript (the hook payload's
`transcript_path`; on Copilot, its OpenTelemetry file export with content capture, only while no OTLP endpoint is
configured, so captured content never reaches a collector) into
`.harness/tmp/trace-content/<squadSessionId>/<agentRunId>.jsonl` on the person's own machine (git-ignored), scanned with
`deny-secrets`' patterns before it is written: a copy with a match is not written, and counted. Each write, and each
`harness run`, deletes copies older than `trace.retentionDays` (default 14, owner decision 113). Copies are never exported, committed or shipped. The
regulated profile rejects `trace.content: local` (owner decision 113); there prompts and responses are kept only where SDD 04 §4 keeps them.

### 9.5 Reading a trace and the scorecard

`harness audit trace [<change>] [--json]` reads one change's trace end to end, in span order: the request (paths and
hashes), the phases and nodes, each node run and agent run with model, tokens, cost and source, duration, tool calls,
policy decisions and errors, the verdicts and review rounds, and the outcome (the plan's status, the index entry, the
PR's state read from GitHub at call time, `releases/<id>.json`; offline the PR's state is stated as unavailable).
Agent runs whose chains are not on this machine are shown from the run records, marked and counted. `--json`
validates against `trace-view.schema.json` (new). No dashboard.

**Scorecard** (in `harness audit trace` and `harness plan status`): per node and per phase, attempts (`plan.json` and
run records), review rounds (the commits that changed each `verdicts/<node>.<gate>.json`), refusals and denials
(guard denials, CLI refusals, model refusals where the route reports them), escalations (questions in
`clarifications.md`, blocked nodes with their reasons, time waiting at human gates), time (run records; phase
wall-clock from the first claim to the last completion) and cost with its source.

### 9.6 Evidence trace summary

`harness evidence build` writes `trace` (a public schema change of `evidence-pack`, approved with D-46): `traceId`;
counts of nodes, attempts, review rounds, agent runs, tool calls, denials, errors, questions and blocked nodes;
tokens, cost (with source) and duration per phase and in total; the outcome; and `unavailable[]` (element and route).
It fills `models[]` and `costUsd` from the run records. Lite and regulated both require it (§2); `evidence-complete`
checks it in the regulated profile.

**Residuals.** The audit chains are local until shipped (D-38 (29)), so a trace read on another machine has the run
records' summaries but not each tool call. Copilot's hook payloads, its OpenTelemetry fields and Claude Code's
headless result fields are checked against the pinned CLIs in M17b; a field that is missing stays unavailable. A
session outside `harness run` (a plain `claude`, the IDE) has no harness-set telemetry or `TRACEPARENT`; its hook
records still carry the plan's trace ID. A client-side cost is an estimate, not billing data.
