---
id: ADR-0003
title: Files under .harness/ stay the change state; run-local state lives on the run volume; memory has its own store
status: Accepted (F-001, 2026-12-11)
date: 2026-12-11
supersedes: sdlc-harness ADR-0003 (carried with this addition)
---

# ADR-0003 — Files under `.harness/` stay the change state

## Context
sdlc-harness keeps all orchestration state in schema-validated files under `.harness/` on the change's branches
and a `harness-state` branch, so state is reviewable in the PR and evidence comes from git history. The owner
kept this model (D-04). A server-side runtime adds state of two other kinds. Run-local state is the Strands session
snapshots, pending interrupts and offloaded tool results. Long-term memory is what the Strands harness keeps between
runs, kept on by D-13 and scoped by D-22.

## Decision
1. **Change state** stays in `.harness/` files, written only through `sdlc_state` (REQ-STA-001, REQ-STA-003). It is
   the clarifications, freeze records, plan, claims, verdicts, gates, evidence, run records and audit.
2. **Run-local state** stays on the run volume: Strands session snapshots, pending interrupts, offloaded tool results
   and the worktrees of paused runs. It is never read by a gate. It is kept until the change's PR merges into its
   base branch, or the change is abandoned, and is then deleted (D-16, REQ-STA-002). In a multi-repository change
   the change's PR is the coordination change PR, which merges last (SDD §6.10).
3. **Long-term memory** is a third kind of state (D-22, REQ-STA-006). It lives in a durable memory store outside
   every repository and outside the run volume, with one folder per repository and agent role. Runs of that
   repository and role read and write it; no gate reads it; its entries are data (REQ-POL-009). It does not expire
   with a change. Maintainers view and delete entries in the console. Each deletion is recorded, without the
   entry's content, in a hash-chained memory audit log on the repository's state branch (SDD §8).
4. The run queue is derived from state (ready nodes, dispatch requests, paused runs), so a restart loses nothing
   (REQ-STA-005, NFR-013).
5. The API may cache what it reads from git; the cache is disposable and rebuilt from git.
6. Secrets the server holds are none of these kinds of state: they live in a secret store (REQ-SEC-007, SDD §10.1).

## Consequences
- No database for change state. Every console view of changes, runs and gates can be rebuilt from git. The Memory
  page is the exception: it reads the memory store, and its deletions are audited in git.
- Git is the coordination mechanism: writes retry on push rejection and stay small, as before.
- Run-local state grows with open changes, not with history: merged and abandoned changes free their space.
- Memory carries what one run learned into later runs of the same repository and role. That is its purpose and its
  risk: it is outside review, so it never decides anything (no gate reads it) and is always shown to the model as
  untrusted data (ADR-0010).
- Scaling past one squad may need an index of runs and changes; that would be a new ADR, not a quiet addition.

## Alternatives considered
- A database for live state with evidence committed at the end — not chosen by the owner (D-04).
- Memory in the run volume — rejected: run-local state is deleted when a change ends (D-16), and memory must
  outlive changes (D-22).
- Memory committed to the product repository — rejected by D-22: it would put unreviewed agent notes into the
  product's history and into every worktree.
