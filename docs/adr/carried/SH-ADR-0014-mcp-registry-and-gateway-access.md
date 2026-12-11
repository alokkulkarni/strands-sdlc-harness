---
id: ADR-0014
title: MCP registry and role-based access enforced at the central gateway
status: Accepted (D-23, D-24, D-25)
date: 2026-10-23
---

> **Carried from sdlc-harness** (commit `21adf8c`). Binding in this repository. Parts that depend on Claude Code, GitHub Copilot, plugins, devcontainers or hooks are superseded by ADR-0001, ADR-0005 and ADR-0006; `harness <command>` reads `sdlc <command>`. IDs in the text below — ADR numbers, decisions (`D-`), questions (`Q-`), constraints (`C-`), milestones — are sdlc-harness's: read them with the prefix `SH-`.


# ADR-0014 — MCP registry and role-based access enforced at the central gateway

## Context
Agents need Jira, Confluence, GitHub, AWS, Azure and internal systems. Client-side controls
differ by platform and plan: Claude Code enforces MCP allowlists by URL or command (C-10);
Copilot's allowlists are enterprise managed settings and its registry policy is a preview that
matches names only (C-09). Third-party servers differ in hosting and identity (C-11). Some
needed servers do not exist.

## Decision
- The platform team owns an **MCP registry** (`governance/mcp-registry.yaml`, aligned with the
  MCP `server.json` format) and a **default-deny access policy** (`governance/mcp-access.yaml`)
  granting servers and tools to agent roles; squads can only narrow.
- Shared MCP servers are reached **only through the central gateway** (LiteLLM, as for models):
  squad = team, keys per person × squad or squad × node role, per-tool allowlists, tool snapshots,
  one audit trail. A direct mode serves bootstrap and fallback.
  Only dev-loop servers without external credentials run locally, except the exceptions listed in
  the registry (for example `snyk`).
- Client config is **generated**: per-agent tool lists, gateway endpoints, managed-settings
  allowlists by URL and command.
- **Identity:** the person in interactive runs; a squad service identity in headless runs. Keys and the
  identity that reaches gateway-hosted servers are minted by the exchange beside the gateway (ADR-0016, D-43).
- Missing servers are built by an **`mcp-engineer`** agent from a template, test-first, and
  registered through a reviewed PR.

## Consequences
- One place to grant, revoke, audit and kill-switch every external tool, on every client.
- The gateway becomes critical for MCP as well as models; it must be highly available.
- Identity pass-through for some servers needs verification (M15 spike, SDD 13 §9).
- In multi-agent interactive sessions the gateway sees the person, squad and session, not each
  subagent; per-agent narrowing relies on the generated `tools` lists and the `mcp-allowlist` hook.
- Squad narrowing of values (projects, accounts) is a hard limit only through squad identities;
  interactively it rests on the person's own permissions plus the hook.
- Destructive tools are never granted in v1.

## Alternatives considered
- Direct connections policed by client allowlists only — rejected: uneven across platforms and
  plans, no tool-level control or single audit.
- Copilot's registry-URL policy as the main control — rejected: preview, name-based matching,
  not prioritised by GitHub; kept as an optional export (REQ-MCP-008).
- A commercial MCP gateway or registry (e.g. Azure API Center) — possible later behind the same
  registry and access files (Q-02 covers the gateway product choice).
