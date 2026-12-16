---
id: ADR-0009
title: Model aliases through the central gateway
status: Accepted (F-001, 2026-12-11; amended under F-002, D-41, D-45; under F-004, D-55, D-58)
date: 2026-12-11
supersedes: sdlc-harness ADR-0004 (carried, reduced to one binding)
---

# ADR-0009 — Model aliases through the central gateway

## Context
sdlc-harness binds each model alias per tool in `governance/models.yaml` and routes what it can through a LiteLLM
gateway backed by Amazon Bedrock in `eu-west-2` with EU geographic profiles (D-09). With one runtime every call
can go through the gateway. In M01 the owner added model routing with fallback (D-27), overrides by pin (D-28), the
Anthropic API as a second provider (D-29), Claude Fable 5.2 through Bedrock's global profile (D-30), a coding route
(D-31), and settled how aliases, routes and budgets fit together (D-32, D-33).

## Decision
- Agents name aliases (`harness/<alias>`): the carried role aliases. Each alias has one `strands` binding, which
  names a task route (`harness/fast`, `harness/reasoning`, `harness/coding`, `harness/policy-classifier`, and
  `harness/bounded` for the bounded-task aliases) (D-32, D-41); `harness/economy` is a step-down target only (D-55). The per-tool bindings go, so `governance/models.yaml`
  becomes version 2 (D-45).
- The gateway is LiteLLM with the Amazon Bedrock AgentCore Gateway behind it (D-27). LiteLLM keeps per-run keys,
  budgets, tags and MCP grants; each task route goes, through a SigV4 signing hop, to an AgentCore rule that picks
  the model and falls back down a chain of at most three models. Chains use Bedrock EU profiles or in-Region `eu-west-2`
  models (`harness/bounded`, D-41). Fable 5.2, which Bedrock offers only globally (D-30) and serves only under the
  `aws_review` data-retention mode, is in no chain and is reached by pin only (D-58).
- A person overrides the model per run or per agent with a pin (`harness/pin/<model>`,
  `harness/pin/anthropic/<model>`), only to models the profile and the run key allow; the override is audited (D-28).
  The Anthropic API, through AgentCore's Anthropic connector, is reached by pin only, never in a chain (D-29).
- The runtime builds the Strands model for the gateway with `LiteLLMModel` in proxy mode (M01 S-05), with the spend
  tags and trace context on every call (REQ-RUN-006). It learns which model served each call from the signing hop's
  response headers (M01 S-19) and records it.
- Near the plan budget, a node dispatched after the plan's tally reaches 80% runs on the task route
  `harness/economy` (Sonnet 5.5, then Sonnet 4.6) when its alias opts in and its eval score on that route meets the
  register's threshold (D-55, SDD §6.7). A running node never switches model. Reviewers, the policy classifier, the
  orchestrator, the release manager, aliases on `harness/fast` and `harness/bounded`, and pins never step down. A
  change of the economy rule reruns the economy evals of every alias that opts in.
- Each task route carries its chain's dearest price at the gateway; the runtime's own tally prices each call at the
  model that served it and decides `paused-budget` (D-33, SDD §6.7).
- The worker mints one gateway key per run, limited to the agent's models and MCP grants and to the run budget, and
  revokes it when the run ends (REQ-SEC-008). The squad's own budget stays the ceiling.
- The worker cannot reach a provider endpoint directly (egress allowlist).

## Consequences
- Audit, budgets, rate limits, region pinning and the kill switch cover all traffic.
- Model changes keep sdlc-harness's rule: the alias's evals pass and a platform approver signs the register entry.
  A chain change is a change for every alias bound to that route (D-32).
- Fallback hides behind the alias at the gateway: LiteLLM prices and reports by alias, so the served model comes
  from the signing hop, and the gateway's price is a conservative ceiling, not the exact cost.
- Step-down trades model quality for cost only where evals show the economy route is good enough for that alias, and
  only between nodes; at the budget itself a plan still pauses.
- Pins and the global Fable 5.2 profile are exceptions to NFR-008's default, each named by a decision and checked
  by a test over the router rules.
