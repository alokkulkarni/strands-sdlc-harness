---
id: ADR-0011
title: Lite and regulated profiles via an overlay plugin
status: Accepted (D-01)
date: 2026-10-23
---

> **Carried from sdlc-harness** (commit `21adf8c`). Binding in this repository. Parts that depend on Claude Code, GitHub Copilot, plugins, devcontainers or hooks are superseded by ADR-0001, ADR-0005 and ADR-0006; `harness <command>` reads `sdlc <command>`. IDs in the text below — ADR numbers, decisions (`D-`), questions (`Q-`), constraints (`C-`), milestones — are sdlc-harness's: read them with the prefix `SH-`.


# ADR-0011 — Lite and regulated profiles via an overlay plugin

## Context
The harness serves a single team (light governance) and a regulated multi-team factory
(attestation, evidence, audit, model risk) from one codebase (D-01).

## Decision
`.harness/config.yaml` selects `lite` or `regulated`. The core gates are the same in
both; the `sdlc-governance` plugin adds attestation, full evidence, hash-chained audit
shipping, stricter thresholds and blocking model-review dates. Merge policy differs:
auto-merge on green (lite) vs auto-merge only after human approval (regulated).

## Consequences
- One harness; teams can move from lite to regulated by configuration.
- The auto-merge in the original orchestrator instructions is preserved for lite and
  constrained for regulated, where branch protection is the real control.

## Alternatives considered
- Two separate harnesses — rejected: divergence and duplicated maintenance.
