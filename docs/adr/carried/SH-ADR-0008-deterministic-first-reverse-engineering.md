---
id: ADR-0008
title: Deterministic-first reverse engineering with citations
status: Accepted (spec freeze 2026-10-23)
date: 2026-10-23
---

> **Carried from sdlc-harness** (commit `21adf8c`). Binding in this repository. Parts that depend on Claude Code, GitHub Copilot, plugins, devcontainers or hooks are superseded by ADR-0001, ADR-0005 and ADR-0006; `harness <command>` reads `sdlc <command>`. IDs in the text below — ADR numbers, decisions (`D-`), questions (`Q-`), constraints (`C-`), milestones — are sdlc-harness's: read them with the prefix `SH-`.


# ADR-0008 — Deterministic-first reverse engineering with citations

## Context
Reverse-engineered documentation and rules will drive migrations in a regulated setting.
LLMs reading large codebases miss things and invent connections.

## Decision
Parsers, dependency tools, SQL analysis and git history build a code graph first
(`graph.sqlite`), exposed through the read-only `code-intel` MCP server. Agents
interpret on top of it. Every claim cites `file:line`; the validator samples citations
and fails the gate on any unsupported claim. Rules reach `sme-confirmed` only through
human review.

## Consequences
- Output is checkable and defensible; confidence levels are explicit.
- More tooling to maintain per language (tree-sitter grammars, stack analysers).
- Without CodeQL licences, call graphs are best effort and marked lower confidence.

## Alternatives considered
- LLM-only reading with embeddings/RAG — rejected: no structural guarantees, poor recall
  for cross-module relationships, unverifiable claims.
