---
id: ADR-0007
title: One container per run, from the runner image
status: Accepted (F-001, 2026-12-11)
date: 2026-12-11
---

# ADR-0007 — One container per run

## Context
By default the Strands sandbox runs commands on the host with the agent process's permissions. Its Docker sandbox
runs commands with `docker exec` in a container someone else starts and stops. sdlc-harness already has a pinned
runner image with every toolchain and an egress proxy (its ADR-0010). The owner accepted a separate delivery sandbox
(P-06, D-12) and made a macOS build host available in v1 (D-17).

## Decision
- The worker starts one container per run from the pinned runner image, mounts only that run's worktree (read-only
  for read-only agents) and a read-only git directory, and removes the container when the run ends or pauses.
- Hardening (REQ-RUN-004): non-root user, all capabilities dropped, no privilege escalation, no Docker socket,
  read-only root filesystem with a scratch tmpfs, CPU, memory, process and time limits, and a network whose only
  route out is the egress proxy. No credentials are injected.
- Per-repository MCP servers that read the worktree (`code-intel`) run inside the run's container over stdio, so
  they see only that run (M01 S-11).
- Container work (the delivery check, tests that need containers) runs in a separate delivery sandbox per check
  (REQ-RUN-016, P-06 accepted by D-12; M01 S-12). Its isolation comes from a user-space kernel, a microVM or a
  separate host, never from a privileged container on the worker host. If none meets the bar, the check runs only in
  the product's own CI.
- The runtime gives the agent a Docker sandbox bound to that container.
- **macOS nodes (v1, D-17)** use the Strands SSH sandbox to a build host registered in `governance/build-hosts.yaml`
  (REQ-RUN-005; SDD §6.5):
  - each run gets its own user and folder, created at the start of the run and removed at its end;
  - only the worker holds the SSH key, and no credential is put on the host;
  - a `commit` copies back only the paths it names, which policy checks as usual.
- Kubernetes (M15): a custom sandbox that executes in the run's pod; that needs its own ADR.

## Consequences
- A run cannot touch the host, other runs, or credentials (NFR-015).
- Container start adds latency to every node; the spike measures it.
- The macOS host is a shared machine, so its per-run isolation is weaker than a container's. Each run's user and
  folder are separate, and M07 tests that two runs on one host cannot read each other's folders (REQ-RUN-005).
