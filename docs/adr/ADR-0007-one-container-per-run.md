---
id: ADR-0007
title: One container per run, from the runner image
status: Proposed (freeze in M02)
date: 2026-12-11
---

# ADR-0007 — One container per run

## Context
By default the Strands sandbox runs commands on the host with the agent process's permissions. Its Docker sandbox
runs commands with `docker exec` in a container someone else starts and stops. sdlc-harness already has a pinned
runner image with every toolchain and an egress proxy (its ADR-0010).

## Decision
- The worker starts one container per run from the pinned runner image, mounts only that run's worktree (read-only
  for read-only agents) and a read-only git directory, and removes the container when the run ends or pauses.
- Hardening (REQ-RUN-004): non-root user, all capabilities dropped, no privilege escalation, no Docker socket,
  read-only root filesystem with a scratch tmpfs, CPU, memory, process and time limits, and a network whose only
  route out is the egress proxy. No credentials are injected.
- Per-repository MCP servers that read the worktree (`code-intel`) run inside the run's container over stdio, so
  they see only that run (M01 S-11).
- Container work (the delivery check, tests that need containers) runs in a separate delivery sandbox per check,
  isolated by a user-space kernel, a microVM or a separate host, never by a privileged container on the worker host
  (REQ-RUN-016, P-06, proposed; M01 S-12).
- The runtime gives the agent a Docker sandbox bound to that container.
- macOS nodes use the SSH sandbox to a registered build host (REQ-RUN-005).
- Kubernetes (M15): a custom sandbox that executes in the run's pod; that needs its own ADR.

## Consequences
- A run cannot touch the host, other runs, or credentials (NFR-015).
- Container start adds latency to every node; the spike measures it.
