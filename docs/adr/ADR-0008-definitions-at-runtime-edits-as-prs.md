---
id: ADR-0008
title: Definitions are loaded at runtime; console edits are pull requests
status: Accepted (F-001, 2026-12-11)
date: 2026-12-11
---

# ADR-0008 — Definitions at runtime; console edits as pull requests

## Context
sdlc-harness defines agents, skills and hooks once and generates platform files from them. With one runtime there
is nothing to generate except the policy bundle. The owner wants tools, skills, sub-agents and permissions
managed from the console, through reviewed changes (D-10).

## Decision
- `definitions/` (agents, skills, profiles, templates) and `governance/` (models, MCP registry and access, build
  hosts) in this repository are the only source. Each run loads them at a pinned commit, recorded in its run record.
- The only compiled artefact is the policy bundle: deterministic, marked, and checked for drift in CI.
- Console editors validate an edit, show the diff and open a PR. CI validates schemas, compiles the bundle and runs
  the evals of every changed agent. A run started after the merge uses the new commit; running runs keep theirs.

## Consequences
- Every permission and prompt change is reviewed and attributable (REQ-POL-008).
- There is no "hot" configuration; urgent changes are urgent PRs.
