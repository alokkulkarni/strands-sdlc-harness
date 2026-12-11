---
id: ADR-0005
title: Critic as a gate subagent, enforced by hooks and CI
status: Accepted (C-04)
date: 2026-10-23
---

> **Carried from sdlc-harness** (commit `21adf8c`). Binding in this repository. Parts that depend on Claude Code, GitHub Copilot, plugins, devcontainers or hooks are superseded by ADR-0001, ADR-0005 and ADR-0006; `harness <command>` reads `sdlc <command>`. IDs in the text below — ADR numbers, decisions (`D-`), questions (`Q-`), constraints (`C-`), milestones — are sdlc-harness's: read them with the prefix `SH-`.


# ADR-0005 — Critic as a gate subagent, enforced by hooks and CI

## Context
The critic/advisor must work across all agents "in tandem". Claude Code agent teams
allow live peer messaging but are experimental, off by default, and do not run in
headless (`-p`) or Agent SDK sessions. Copilot surfaces have no equivalent.

## Decision
The critic is a **gate**: the orchestrator invokes it in a fresh context at the end of
every node that requires it; it records a verdict with `harness gate record` (its only
write). `harness plan complete` refuses a node without passing verdicts; hooks stop the
orchestrator's session while dispatched nodes are unresolved and stop a reviewer finishing
without recording its verdict (event mapping in SDD 03 §6) — authors are never blocked, so
there is no deadlock. The required CI check `harness gate verify` under branch protection is
the final control.
Review verdicts record the reviewer's agent session and every author's (squad session, change, agent,
agent run); `harness gate verify` rejects a review whose reviewer agent or agent run equals any
author's (D-27). A gate an agent records on its own node is an attestation, re-checked mechanically
instead of by comparing sessions.
Agent teams may be used interactively as an optional enhancement, never as a control.

## Consequences
- Works identically on every executor, headless included.
- Review is auditable (verdict files in the PR).
- No real-time back-and-forth during a phase; feedback arrives at phase boundaries,
  with up to 3 rework attempts before a human is involved.

## Alternatives considered
- Agent teams as the primary mechanism — rejected: experimental and interactive-only.
- Critic only in CI — rejected: feedback too late and too costly to act on.
