---
id: ADR-0003
title: Files under .harness/ stay the change state; run-local state lives on the run volume
status: Proposed (freeze in M02)
date: 2026-12-11
supersedes: sdlc-harness ADR-0003 (carried with this addition)
---

# ADR-0003 — Files under `.harness/` stay the change state

## Context
sdlc-harness keeps all orchestration state in schema-validated files under `.harness/` on the change's branches
and a `harness-state` branch, so state is reviewable in the PR and evidence comes from git history. The owner
kept this model (D-04). A server-side runtime adds state of a different kind: Strands session snapshots,
pending interrupts and offloaded tool results.

## Decision
1. Change state — clarifications, freeze records, plan, claims, verdicts, gates, evidence, run records, audit —
   stays in `.harness/` files, written only through `sdlc_state` (REQ-STA-001, REQ-STA-003).
2. Run-local state — Strands session snapshots, pending interrupts, offloaded tool results and the worktrees of
   paused runs — stays on the run volume, is never read by a gate and expires (REQ-STA-002).
3. The run queue is derived from state (ready nodes, dispatch requests, paused runs), so a restart loses nothing
   (REQ-STA-005, NFR-013).
4. The API may cache what it reads from git; the cache is disposable and rebuilt from git.
5. Secrets the server holds are neither change state nor run-local state: they live in a secret store (REQ-SEC-007,
   SDD §10.1).

## Consequences
- No database. Every console view can be rebuilt from git.
- Git is the coordination mechanism: writes retry on push rejection and stay small, as before.
- Scaling past one squad may need an index of runs and changes; that would be a new ADR, not a quiet addition.

## Alternatives considered
- A database for live state with evidence committed at the end — not chosen by the owner (D-04).
