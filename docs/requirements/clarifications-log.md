---
title: Clarifications log
status: Draft v0.1 — not frozen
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
