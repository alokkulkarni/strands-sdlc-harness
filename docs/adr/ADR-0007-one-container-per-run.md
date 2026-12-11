---
id: ADR-0007
title: One container per run, from the runner image
status: Proposed (freeze in M00)
date: 2026-12-11
---

# ADR-0007 — One container per run

## Context
By default the Strands sandbox runs commands on the host with the agent process's permissions. Its Docker sandbox
runs commands with `docker exec` in a container someone else starts and stops. sdlc-harness already has a pinned
runner image with every toolchain and an egress proxy (its ADR-0010).

## Decision
- The worker starts one container per run from the pinned runner image, mounts only that run's worktree, routes
  egress through the proxy's allowlist, injects no credentials, and removes the container when the run ends.
- The runtime gives the agent a Docker sandbox bound to that container.
- macOS nodes use the SSH sandbox to a registered build host (REQ-RUN-005).
- Kubernetes (M15): a custom sandbox that executes in the run's pod; that needs its own ADR.

## Consequences
- A run cannot touch the host, other runs, or credentials (NFR-015).
- Container start adds latency to every node; the spike measures it.
