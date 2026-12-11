---
id: ADR-0006
title: Typed harness tools; credentials stay outside the sandbox
status: Proposed (freeze in M00)
date: 2026-12-11
---

# ADR-0006 — Typed harness tools; credentials stay outside the sandbox

## Context
In sdlc-harness, agents ran `git`, `gh` and `harness` through the shell with the person's or the runner's
credentials, and the hooks parsed command lines to police them (with documented residual risk from wrappers,
aliases and scripts). With our own runtime, those operations can be tools.

## Decision
- Plan, gate, git-write, pull-request and dispatch operations are typed tools (`sdlc_tools`) that the worker
  executes outside the sandbox, with credentials only the worker holds (squad GitHub App, gateway key).
- Inside the sandbox the shell may read git (`status`, `diff`, `log`, `show`); `git commit`, `git push`, `gh`
  and `sdlc` through the shell are denied by policy.
- Jira and other services are MCP servers reached through the gateway, which holds their credentials.

## Consequences
- No credential can be printed, copied or misused from inside a run (REQ-RUN-007).
- Policy reads typed arguments (branch, paths, PR number) instead of parsing shell lines.
- Each typed tool needs its own tests and schema; the tool set is small and versioned.
