---
id: ADR-0007
title: Open Knowledge Format (OKF) v0.1 for documentation
status: Accepted (D-16)
date: 2026-10-23
---

> **Carried from sdlc-harness** (commit `21adf8c`). Binding in this repository. Parts that depend on Claude Code, GitHub Copilot, plugins, devcontainers or hooks are superseded by ADR-0001, ADR-0005 and ADR-0006; `harness <command>` reads `sdlc <command>`. IDs in the text below — ADR numbers, decisions (`D-`), questions (`Q-`), constraints (`C-`), milestones — are sdlc-harness's: read them with the prefix `SH-`.


# ADR-0007 — OKF v0.1 for documentation

## Context
Documentation must serve people and agents, live in git, show relationships as a graph,
and cover both forward-engineered and reverse-engineered knowledge.

## Decision
Use OKF v0.1 bundles (markdown + YAML frontmatter, cross-linked) in `docs/knowledge/`,
with a harness profile adding fields (`type`, `sources`, `status`, `changeId`,
`confidence`). Validate in CI; publish the OKF static HTML graph viewer; diagrams in
draw.io with PNG and PDF exports.

## Consequences
- No documentation platform dependency; docs reviewed in PRs.
- Agents get structured, linkable context with progressive disclosure via `index.md`.
- OKF is v0.1 and young; the harness pins the spec version and isolates parsing in
  `okf-tools` so spec changes are absorbed in one package.

## Alternatives considered
- Confluence/wiki as primary — rejected: outside git, weak for agents. (Publishing a
  copy to Confluence remains possible via the Atlassian MCP.)
- Plain markdown without a format — rejected: no graph semantics, inconsistent frontmatter.
