---
id: ADR-0002
title: Python backend, TypeScript console
status: Accepted (F-001, 2026-12-11)
date: 2026-12-11
---

# ADR-0002 — Python backend, TypeScript console

## Context
The owner chose a Python backend and a TypeScript console (D-03). sdlc-harness's tooling is TypeScript, so its
state and gate logic has to be ported; its `code-intel` MCP server is TypeScript and carries over as is (D-06).

## Decision
- Backend: Python 3.12, one uv workspace of packages (`sdlc_core`, `sdlc_state`, `sdlc_policy`,
  `sdlc_runtime`, `sdlc_tools`, `sdlc_worker`, `sdlc_api`, `sdlc_cli`); pytest, ruff, mypy `--strict`,
  Pydantic v2 for every schema; FastAPI for the API.
- Console: TypeScript strict, React with Vite, Vitest and Playwright, pnpm.
- Shared contracts: the Pydantic models export JSON Schema; the console's types are generated from it and CI
  fails on drift.
- `code-intel` stays a TypeScript MCP server, run from the runner image (Node 22).

## Consequences
- Two languages to build and run; the boundary is the API's JSON Schema.
- Porting rule: each ported behaviour brings its sdlc-harness test cases first, then the code (CLAUDE.md rule 11).

## Alternatives considered
- TypeScript end to end — rejected by D-03.
