---
title: Clarifications log
status: Draft v0.1 — not frozen
---

# Clarifications log

Decisions the owner (@alokkulkarni) made before the spec, and the questions still open. A decision here
binds the requirements, the SDD and the ADRs; changing one needs a new entry that supersedes it.

## Decisions (2026-12-11)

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
| D-11 | The repository is `alokkulkarni/strands-sdlc-harness` on GitHub (answers Q-01). | P-04 |

## Proposed by the spec author, for the owner to confirm at freeze

| ID | Proposal | Why |
|----|----------|-----|
| P-01 | Every plan node runs as its own run: a fresh Strands harness agent in its own session and sandbox. The orchestrator dispatches nodes through typed tools; it does not host specialists in its own process (`as_tool()`). | Matches sdlc-harness node isolation and fresh-context review; the Python docs do not confirm that interrupts propagate through agents used as tools. |
| P-02 | Git, GitHub, Jira and gate operations are typed tools that the worker executes outside the sandbox; agents never run `git push`, `gh` or the `sdlc` CLI through the shell. | Credentials stay out of the sandbox; policy reads typed arguments instead of parsing shell lines. |
| P-03 | Strands harness defaults overridden: long-term memory off, the built-in generalist subagent off, the programmatic tool caller off, `web_search` off, `web_fetch` only through the egress proxy. | Memory is unreviewed state across changes; the generalist is an unnamed agent; the programmatic tool caller isolates code but not the tools it calls. |
| P-04 | Python import packages `sdlc_*` and the CLI command `sdlc` (the repository name is D-11). | Avoids a clash with the `harness` CLI while both exist. |

## Open questions (answer before the spec freezes)

| ID | Question | Default if unanswered |
|----|----------|-----------------------|
| Q-02 | What happens to sdlc-harness: maintenance only, or archived once this harness completes a change end to end? | Maintenance only until M13 passes, then archived |
| Q-03 | How many runs may one squad have in flight at once (worker and sandbox sizing)? | 4 concurrent node runs |
| Q-04 | How long is run-local state (session snapshots, offloaded tool results) kept? | 30 days |
| Q-05 | Is a macOS build host available in v1 for Swift and iOS work? | No: iOS nodes are out of v1; Android, Flutter and web stay in |
| Q-06 | Which identity provider and group names map to the console roles? | OIDC with Dex locally; IdP chosen before M07 |
| Q-07 | Multi-repository changes in v1, or later? | Later; v1 carries three-level branching for single-repository changes |
| Q-08 | Do tool-call approvals apply in the lite profile, or only in regulated? | Regulated only; lite lists them as optional per agent |
