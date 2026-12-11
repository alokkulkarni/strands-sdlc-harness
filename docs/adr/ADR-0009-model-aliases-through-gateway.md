---
id: ADR-0009
title: Model aliases through the central gateway
status: Proposed (freeze in M02)
date: 2026-12-11
supersedes: sdlc-harness ADR-0004 (carried, reduced to one binding)
---

# ADR-0009 — Model aliases through the central gateway

## Context
sdlc-harness binds each model alias per tool in `governance/models.yaml` and routes what it can through a LiteLLM
gateway backed by Amazon Bedrock in `eu-west-2` with EU geographic profiles (D-09). With one runtime every call
can go through the gateway.

## Decision
- Agents name aliases (`harness/<alias>`). Each alias has one `strands` binding.
- The runtime builds the Strands model for the gateway (provider class settled in the M01 spike) with the spend
  tags and trace context on every call (REQ-RUN-006).
- The worker mints one gateway key per run, limited to the agent's models and MCP grants and to the run budget, and
  revokes it when the run ends (REQ-SEC-008). The squad's own budget stays the ceiling.
- The worker cannot reach a provider endpoint directly (egress allowlist).

## Consequences
- Audit, budgets, rate limits, region pinning and the kill switch cover all traffic.
- Model changes keep sdlc-harness's rule: the alias's evals pass and a platform approver signs the register entry.
