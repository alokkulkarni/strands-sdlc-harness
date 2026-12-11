---
id: ADR-0006
title: Typed harness tools; credentials stay outside the sandbox
status: Accepted (F-001, 2026-12-11) — rests on P-02, accepted by D-12
date: 2026-12-11
---

# ADR-0006 — Typed harness tools; credentials stay outside the sandbox

## Context
In sdlc-harness, agents ran `git`, `gh` and `harness` through the shell with the person's or the runner's
credentials, and the hooks parsed command lines to police them (with documented residual risk from wrappers,
aliases and scripts). With our own runtime, those operations can be tools. The owner accepted this as P-02 (D-12).

## Decision
- Plan, gate, git-write, pull-request, release and dispatch operations are typed tools (`sdlc_tools`) that the
  worker executes outside the sandbox, with credentials only the worker holds. `docs/sdd/command-map.md` maps every
  carried agent command to a typed tool, a sandbox command or nothing.
- Inside the sandbox the shell may read git (`status`, `diff`, `log`, `show`) against a read-only git directory,
  and run the `sdlc` analysis commands that write only in the worktree (`re`, `docs diagram`, `characterise`).
  `git commit`, `git push`, `gh` and every state-changing `sdlc` command are denied there by policy.
- The worker runs git only against the git directory it owns — never one named by a `.git` file in the worktree —
  with hooks, `fsmonitor` and filters off; policy denies writes under `.git` (REQ-RUN-007).
- Typed tools that change something outside the run carry an operation key, so a resumed run never repeats them
  (REQ-RUN-015).
- Jira and other services are MCP servers reached through the gateway, which holds their credentials.
- The same boundary holds on the macOS build host (SDD §6.5): the worker holds the SSH key, and the host gets a
  worktree copy and a read-only git directory copy, never a credential.
- In a multi-repository change (SDD §6.10) the typed tools take the node's repository from the plan; no new tool is
  needed.

## Consequences
- No credential can be printed, copied or misused from inside a run (REQ-RUN-007).
- Policy reads typed arguments (branch, paths, PR number, repository) instead of parsing shell lines.
- Each typed tool needs its own tests and schema; the tool set is small and versioned.
