---
id: ADR-0001
title: A Strands-native runtime replaces Claude Code and GitHub Copilot
status: Accepted (F-001, 2026-12-11)
date: 2026-12-11
---

# ADR-0001 — A Strands-native runtime replaces Claude Code and GitHub Copilot

## Context
sdlc-harness runs its agents inside Claude Code and GitHub Copilot, through plugins generated from one set of
definitions, with hooks as the enforcement point. Much of its code exists to absorb differences between those
tools: payload shapes, hook events, model limits, cloud-agent fallbacks. The owner wants a harness driven from
a web console, with tools, skills, sub-agents and permissions managed there, and has decided that Strands replaces
both tools (D-01) in a new repository (D-02).

The Strands harness returns a fully assembled agent — shell and file tools, skills, MCP servers, sessions,
context management, interventions and a pluggable sandbox — as a plain Strands `Agent`, so every part can be
narrowed or replaced. It is versioned below 1.0 and has already made breaking changes (its subagents page lists them). Facts here are from
the Strands documentation read on 2026-12-11 (SDD §1).

## Decision
Run every agent on the Strands **Python** harness (`strands-harness`), pinned to an exact version. Only the
`sdlc_runtime` package imports `strands`; everything else talks to it through our own interfaces. sdlc-harness
(commit `21adf8c`) is the source of the carried content (agents, skills, rules, evals, fixtures, `code-intel`).

## Consequences
- One runtime: no generator for platform files, no hook payload normalisation, no capability matrix.
- We own the tool loop, so policy, sandboxing and credentials are enforced in one place (ADR-0005…0007).
- The IDE route is gone; people work in the console and on GitHub.
- A pre-1.0 dependency: upgrades are PRs gated by the eval suite and the policy parity tests (NFR-012).
- The state and gate engine is rebuilt in Python by porting sdlc-harness's tests first (ADR-0002).

## Alternatives considered
- **Add Strands to sdlc-harness as a third platform** — rejected by D-01/D-02: it keeps parity work for
  surfaces that are being retired.
- **The managed AgentCore harness** — not for v1: less portable (NFR-001) and London availability unconfirmed.
  It runs Strands too, so it stays a candidate target after M15.
