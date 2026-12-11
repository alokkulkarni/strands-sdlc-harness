---
id: ADR-0009
title: Migrate through intent, protected by characterisation tests
status: Accepted (D-07)
date: 2026-10-23
---

> **Carried from sdlc-harness** (commit `21adf8c`). Binding in this repository. Parts that depend on Claude Code, GitHub Copilot, plugins, devcontainers or hooks are superseded by ADR-0001, ADR-0005 and ADR-0006; `harness <command>` reads `sdlc <command>`. IDs in the text below — ADR numbers, decisions (`D-`), questions (`Q-`), constraints (`C-`), milestones — are sdlc-harness's: read them with the prefix `SH-`.


# ADR-0009 — Migrate through intent, protected by characterisation tests

## Context
The harness must support legacy modernisation, version upgrades, cross-language
migration and monolith decomposition. Line-by-line translation carries over accidental
complexity and hides behaviour changes.

## Decision
All migrations: reverse engineer → characterise current behaviour → language-neutral
target spec from confirmed rules and contracts → build through the normal TDD pipeline
→ prove equivalence (differential tests, then parallel run or shadow traffic) → cutover.
Version upgrades apply deterministic recipes (OpenRewrite, .NET Upgrade Assistant,
`ng update`, codemods) before any model edits.

## Consequences
- Behaviour is pinned before change; regressions surface as test failures.
- Target code fits target idioms rather than mirroring legacy structure.
- Up-front cost of characterisation and SME review; justified by risk reduction.

## Alternatives considered
- Direct LLM translation of source files — rejected for anything beyond trivial code.
