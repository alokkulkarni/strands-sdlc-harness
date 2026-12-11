---
id: ADR-0010
title: One runner image for local, devcontainer and CI
status: Accepted (D-05)
date: 2026-10-23
---

> **Carried from sdlc-harness** (commit `21adf8c`). Binding in this repository. Parts that depend on Claude Code, GitHub Copilot, plugins, devcontainers or hooks are superseded by ADR-0001, ADR-0005 and ADR-0006; `harness <command>` reads `sdlc <command>`. IDs in the text below — ADR numbers, decisions (`D-`), questions (`Q-`), constraints (`C-`), milestones — are sdlc-harness's: read them with the prefix `SH-`.


# ADR-0010 — One runner image for local, devcontainer and CI

## Context
The harness must run locally in Docker as well as in CI and on developer machines,
with the same toolchains everywhere (reproducibility, NFR-011). The Copilot cloud agent
cannot run in a custom container (C-07). iOS needs macOS (C-06).

## Decision
Tool versions live in `docker/versions.env`; one install script builds `runner-core`
and `runner-mobile` and is reused by `copilot-setup-steps.yml`. A Compose stack adds
gateway, egress proxy, code-intel, OKF viewer and OpenTelemetry. iOS work runs in host
mode on macOS or on macOS runners.

## Consequences
- Same behaviour locally, in devcontainers and in Actions.
- Large images (toolchains for seven stacks); split core/mobile and cache layers.
- Mobile emulators need KVM.

## Alternatives considered
- Per-stack images — rejected for v1: more images to keep in sync; revisit if size hurts.
