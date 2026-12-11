---
id: ADR-0013
title: All-agent squads on a platform; Jira features as the unit of work
status: Accepted (D-21, D-22)
date: 2026-10-23
---

> **Carried from sdlc-harness** (commit `21adf8c`). Binding in this repository. Parts that depend on Claude Code, GitHub Copilot, plugins, devcontainers or hooks are superseded by ADR-0001, ADR-0005 and ADR-0006; `harness <command>` reads `sdlc <command>`. IDs in the text below — ADR numbers, decisions (`D-`), questions (`Q-`), constraints (`C-`), milestones — are sdlc-harness's: read them with the prefix `SH-`.


# ADR-0013 — All-agent squads on a platform; Jira features as the unit of work

## Context
Delivery today is organised as squads (business analyst, designer, developers, testers,
documenter) on a platform, working on features from Jira, with a release team shared across
squads. Several squads work on several features at once. The harness so far modelled one
change at a time and had no notion of team capacity, ownership or cross-team conflicts.

## Decision
- A **platform** (`platform.yaml`) groups repos with path ownership, **squads**
  (`squads/<id>.yaml`) and a shared **release team**.
- Squads are **all-agent**: each delivery role maps to agents with a number of parallel
  instances; people act only at gates (product owner, tech lead, SMEs, release approvers).
- A **Jira feature** is the unit of work: one feature = one change = one plan. Jira holds
  business status, questions and acceptance; the harness holds plan state.
- Coordination across features uses files: a `harness-state` branch in the platform repo with
  one index file per active feature (slots, footprint, spend, acceptance), merge locks and release
  records, updated with optimistic retries that re-read before deciding. `harness init` creates
  `harness-state` from the start (in the product repo in single-team mode) and change IDs are allocated
  on it from M3; slots, leases, merge locks and release records follow in M16 (D-28).
- A feature's plan ends at merge, non-prod deploy and docs; releases are platform-level (repo-level
  in single-team mode).
  Feature branches are cut from the integration branch and agents merge only into it; humans promote
  integration → `release/<version>` → `main` (D-26).
- Human decisions from Jira count only as transitions or fields by listed owners, not created
  through the gateway.
- Overlaps are found from footprints; cross-squad overlaps need `cross-squad-approval`.
- Two new gates: `cross-squad-approval` and `feature-acceptance`.

## Consequences
- Capacity and cost are controlled per squad (roster instances, WIP, gateway team budget).
- Conflicts between features surface at planning time instead of at merge.
- The platform repo becomes a required piece for multi-squad use; single-team mode keeps a
  default platform in the product repo.
- Jira availability matters for intake and status, but never blocks local work (outbox).

## Alternatives considered
- Hybrid squads where every agent works under a named person — not chosen (D-21); still
  possible by adding people as gate owners.
- GitHub Issues as the feature source — not chosen (D-22); GitHub issues remain the dispatch
  mechanism for the Copilot cloud agent (ADR-0012).
- A central scheduler service — rejected for v1: files and git keep the design consistent with
  ADR-0003 and need no extra service.
