---
title: SDD 04 — Model routing and gateway
status: Carried from sdlc-harness, where it was frozen; here a draft until the M02 freeze
facts-checked: 2026-10-23 (Claude Code on Bedrock, Copilot BYOK: 2026-11-05; telemetry and spend log: 2026-11-09)
---

> **Carried from sdlc-harness** (commit `21adf8c`). Binding here as adapted by `docs/requirements/carry-over.md` and `docs/sdd/SDD.md`. Parts that depend on Claude Code, GitHub Copilot, plugins, generated files or hooks are superseded by SDD §6–§9 and ADR-0001, ADR-0005, ADR-0006; `harness <command>` reads `sdlc <command>`. Links to diagrams and other files in the text point into sdlc-harness.


# SDD 04 — Model routing and gateway

![Model routing](../architecture/png/a06-model-routing.png)

## 1. What the platforms allow (facts that shape this design)

| Fact | Source |
|------|--------|
| Claude Code runs **Claude models only**, from one provider per session (Anthropic API, Bedrock, Vertex/Agent Platform, Foundry, or a gateway). Anthropic does not support routing Claude Code to non-Claude models through any gateway. | code.claude.com/docs/en/llm-gateway |
| A Claude Code gateway must expose Anthropic Messages (`/v1/messages`) or Bedrock InvokeModel, pass `anthropic-beta`/`anthropic-version` through, keep SSE streaming and `cache_control`. | code.claude.com/docs/en/llm-gateway-connect |
| Claude Code sends `x-claude-code-agent-id` and `x-claude-code-parent-agent-id`, so a gateway can attribute calls per subagent. | code.claude.com/docs/en/llm-gateway-protocol |
| A subagent's `model` accepts an alias, `inherit` or a full model ID. | code.claude.com/docs/en/sub-agents |
| Copilot custom agents can pin `model` (string or array in VS Code; `models[]` in CLI). Copilot offers Claude, GPT, Gemini, Grok and other models, controlled by org/enterprise policy. | docs.github.com/en/copilot/reference/ai-models/supported-models |
| Claude Code calls Bedrock itself with `CLAUDE_CODE_USE_BEDROCK=1`, using the AWS SDK's default credential chain (profile, IAM Identity Center, `aws login`, environment) or a Bedrock API key; the region comes from `AWS_REGION`, then `AWS_DEFAULT_REGION`, then the profile, else `us-east-1`; an `eu-*` region makes it prefer `eu.` inference profiles, a preference, not a guarantee (`ANTHROPIC_BEDROCK_REGION_PREFIX` sets it; `modelOverrides` maps an Anthropic model ID to a Bedrock profile ID or ARN, sent unchanged). A settings file's `env` replaces the inherited shell value (in most sessions); settings precedence is managed, then command line, then local, project and user. The VS Code extension shares `~/.claude/settings.json` with the CLI. | code.claude.com/docs/en/amazon-bedrock · code.claude.com/docs/en/settings · code.claude.com/docs/en/env-vars · code.claude.com/docs/en/vs-code |
| Copilot BYOK: local BYOK in IDEs and CLI (CLI provider types `openai`, `azure`, `anthropic`; no Bedrock provider type, no AWS signing); enterprise/org BYOK (preview) includes AWS Bedrock, with a key an enterprise or organisation owner adds in GitHub's settings. **No BYOK for the cloud agent.** | docs.github.com/en/copilot/concepts/models/bring-your-own-key · docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/use-byok-models · docs.github.com/en/copilot/how-tos/administer-copilot/manage-for-enterprise/use-your-own-api-keys |
| Claude Code's own OpenTelemetry (`CLAUDE_CODE_ENABLE_TELEMETRY=1`, OTLP logs and metrics exporters, read from the environment, the person's user settings or managed settings, not from project or local settings; a settings value outranks the environment) emits per request `claude_code.api_request` (model, input, output and cache tokens, `cost_usd` as a client-side estimate, `duration_ms`) and `claude_code.api_error` (`error`, `status_code`, `duration_ms`, `attempt`), and per tool `claude_code.tool_result` (success, duration); prompts, responses and tool inputs are redacted unless `OTEL_LOG_USER_PROMPTS`, `OTEL_LOG_ASSISTANT_RESPONSES` or `OTEL_LOG_TOOL_DETAILS` is set; `OTEL_RESOURCE_ATTRIBUTES` adds custom attributes. Traces, and with them reading an inbound `TRACEPARENT` (`-p` sessions only) and sending a `traceparent` header (to a gateway only with `CLAUDE_CODE_PROPAGATE_TRACEPARENT=1`, never to Bedrock), need the beta `CLAUDE_CODE_ENHANCED_TELEMETRY_BETA=1`. `claude -p --output-format json` reports `total_cost_usd` (an estimate); its other result fields are checked against the pinned CLI (M17b). | code.claude.com/docs/en/monitoring-usage, /headless, /agent-sdk/cost-tracking (2026-11-09) |
| LiteLLM v1.104.3 takes request tags from the `x-litellm-tags` header unless a body `tags` list replaces them, and adds a User-Agent tag. Its spend log row holds, per call, the request ID, the hashed key, `spend`, prompt, completion and total tokens, `startTime`, `endTime`, `request_duration_ms`, `completionStartTime`, `model`, `model_group`, the key's user and team, `request_tags` (from `x-litellm-tags`), `session_id`, `status` and, on failure, `metadata.error_information`; prompts and responses are not stored unless `store_prompts_in_spend_logs` is set. Its OpenTelemetry callback (`callbacks: ["otel"]`) joins an inbound `traceparent` and exports messages unless `turn_off_message_logging` is set. | LiteLLM source at v1.104.3 (`schema.prisma`, `spend_tracking_utils.py`, `integrations/opentelemetry.py`); docs.litellm.ai/docs/proxy/logging, /observability/opentelemetry_integration (2026-11-09) |
| Bedrock serves Claude through Messages/Converse/Invoke, and non-Claude models (GPT, Qwen, Kimi, DeepSeek, Nova, Llama…) through Chat Completions/Responses and/or Converse. | docs.aws.amazon.com/bedrock/latest/userguide/endpoints.html |
| From eu-west-2, classic Bedrock offers in-Region Claude only for older models (Opus 4.6, Sonnet 4.6 as of Aug 2026); newer Claude models are reached through EU geographic profiles, which can process requests in other EU Regions. Destinations must be checked per source Region with `aws bedrock get-inference-profile --region eu-west-2`. | aws.amazon.com/blogs/machine-learning/enforcing-data-residency-with-single-region-claude-code-on-amazon-bedrock · docs.aws.amazon.com/bedrock/latest/userguide/inference-profiles-support.html |

**Consequence (C-01, C-02):** "any Bedrock model on any agent" holds on Copilot IDE and
CLI via the gateway. On Claude Code, agents run Claude (Anthropic API or Bedrock);
non-Claude Bedrock models are reachable from Claude Code only through the
`model-tasks` MCP server for bounded steps. The Copilot cloud agent uses GitHub-hosted
models under compensating controls.

## 2. Model register — `governance/models.yaml`

Owned by the platform team (D-10). Agents reference aliases only (REQ-MDL-001).
Schema: [`model-register.schema.json`](../../packages/core/schemas/model-register.schema.json);
example: [`specs/examples/models.yaml`](../../specs/examples/models.yaml).

Each alias has:
- `role` — the job it serves (used to pick eval suites);
- `bindings` per platform: `claude-code`, `copilot-ide`, `copilot-cli`, `copilot-cloud`,
  `model-tasks`;
- per binding: `provider`, `model`, `via` (`gateway` | `copilot-hosted`), `region`,
  `routedViaGateway` (required: `true` via the gateway, `false` for copilot-hosted),
  `destinationRegions` (required for Bedrock: every Region the inference profile may process in),
  `compensatingControls` (when not routed);
- `governance`: `approvedBy`, `approvedOn`, `reviewBy`, `evalScores` per role,
  `dataClassifications` allowed.

Bindings map to executors as in SDD 02 §4: `claude-code` and `claude-code-headless` → `claude-code`;
`copilot-ide` → `copilot-ide`; `copilot-cli` → `copilot-cli`; `copilot-cloud` → `copilot-cloud`;
`macos-host` → the binding of the tool running there.

Validation rules (`harness models validate`, CI check `model-register`):
1. A `claude-code` binding must be a Claude model (C-01).
2. A `copilot-cloud` binding must be a GitHub-hosted model and must list compensating controls.
3. `region` (source Region) must be in the approved list — `eu-west-2` (D-19) — and Bedrock bindings use
   EU geographic inference profiles whose recorded `destinationRegions` are all inside the EU.
4. `reviewBy` must be in the future (REQ-GOV-007).
5. `evalScores[role]` must meet the threshold (default 0.8). Checked only with `--strict`
   (placeholder scores are 0.0 until the M06 evals).
6. Every executor an agent lists must have a binding for that agent's alias; an agent listing
   `macos-host` needs both `claude-code` and `copilot-cli` bindings.

## 3. Default tiering (starting point, adjusted by evals)

| Alias | Agents | Claude Code binding | Copilot binding |
|-------|--------|---------------------|-----------------|
| `harness/orchestrator` | orchestrator | Claude Opus (strongest) | Claude Opus |
| `harness/spec` | spec-author | Claude Opus | Claude Opus |
| `harness/critic` | critic | Claude Opus | Claude Opus (or a different vendor's top model for diversity) |
| `harness/validator` | validator | Claude Opus | Claude Opus |
| `harness/re-rules` | rules-extractor | Claude Opus | Claude Opus |
| `harness/migration` | migration-planner | Claude Opus | Claude Opus |
| `harness/analyst` | requirements-analyst | Claude Sonnet | Claude Sonnet |
| `harness/designer` | ux-designer, drawio-architect, ui-reverse-engineer | Claude Sonnet | Claude Sonnet |
| `harness/coder` | 7 coders, upgrade-engineer, mcp-engineer | Claude Sonnet | Claude Sonnet or GPT coding model (eval-gated) |
| `harness/tester` | QA agents, characterisation-tester | Claude Sonnet | Claude Sonnet |
| `harness/security` | security-reviewer | Claude Sonnet | Claude Sonnet |
| `harness/release` | release-manager | Claude Sonnet | Claude Sonnet |
| `harness/re-mapper` | repo-cartographer, dependency-analyst | Claude Haiku | Claude Haiku or Bedrock open-weight via BYOK |
| `harness/documenter` | okf-documenter | Claude Haiku | Claude Haiku |
| `tasks/bulk-summarise`, `tasks/classify`, `tasks/extract` | `model-tasks` callers | Any approved Bedrock model via gateway | same |

Critic diversity: in the regulated profile, the critic may be bound to a different
model family from the authors on Copilot surfaces, so reviews are not graded by the
same model that wrote the work. On Claude Code the critic stays Claude (C-01) and gets
diversity from a different tier and a fresh context.

## 4. The gateway

Reference implementation: **LiteLLM** in Docker for local and self-hosted use
(ADR-0004, Q-02), pinned at v1.104.3 until a release passes M06's checks (D-43 B5). AWS reference: LiteLLM on ECS
Fargate or EKS ("Guidance for Multi-Provider Generative AI Gateway on AWS"). The reference hosted gateway is one small VM
in `eu-west-2` running `docker/selfhost/bootstrap.sh` behind Caddy's TLS, at `https://gateway.<your-domain>`, the organisation's
own name (HTTPS only; D-43 B7). The project's own checks run it on localhost or a local VM, with Caddy's local CA and a
`localhost` or `*.test` name, never a public domain (owner decision 86, D-44 (10)).
The exchange runs beside it (ADR-0016).

| Concern | Design |
|---------|--------|
| Endpoints | Anthropic Messages (`/v1/messages`) for Claude Code and Copilot `anthropic` BYOK; OpenAI Chat Completions/Responses for Copilot `openai` BYOK and `model-tasks`. |
| Backends | Anthropic API; Bedrock Claude (Messages/Invoke); Bedrock non-Claude (Chat Completions/Converse). |
| Routing | Model name → backend from `models.yaml` (generated by `gateway-config`). Different Claude models in one Claude Code session can go to different providers because the gateway decides the backend per model. |
| Identity | Short-lived per-person keys via SSO (`harness login`) and per-squad keys for headless runs, minted by the exchange (ADR-0016); one gateway team per squad (SDD 12, SDD 13 §6). |
| Attribution | `x-claude-code-agent-id`/`parent-agent-id` headers, plus `x-harness-change-id`, `x-harness-node-id` and `x-harness-squad-session-id` (D-27) set by the harness where the client allows custom headers (verify in M6); `x-litellm-tags` from `HARNESS_GATEWAY_TAGS`, which gains `trace:<traceId>` and, in a node session, `node:<id>`, and `traceparent` from `model-tasks` (SDD 10 §9.3, D-46). |
| Budgets | Per key, per team, per alias; monthly and per-run. |
| Guardrails | PII redaction and content guardrails (e.g. Bedrock Guardrails) per data classification. |
| Region pinning | Source Region `eu-west-2`; EU geographic inference profiles (processing may occur in other EU Regions, e.g. Frankfurt, Ireland, Paris). The gateway refuses global (`global.`) profiles. In-Region-only processing in London is possible only for older Claude models (Opus/Sonnet 4.6 as of Aug 2026), so it is not the default. |
| Kill switch | Disable an alias or model centrally; clients get a clear error and the plan pauses. |
| MCP | The same gateway proxies MCP servers: one endpoint per registry server, per-tool allowlists, tool snapshots and audit (SDD 13). |
| Fallback | Allowed only between bindings approved for the same data classification. |
| Audit | Request metadata (and, in regulated mode, prompts/responses per retention policy) to Postgres + OpenTelemetry + object storage with retention lock. With an OTLP endpoint configured, `gateway-config` renders LiteLLM's OpenTelemetry callback with `turn_off_message_logging: true`; `store_prompts_in_spend_logs` is set only for this row's regulated retention, by the platform team's gateway configuration, never by the trace (ADR-0017, SDD 10 §9; owner decision 107). |

### Client configuration

| Client | How it reaches the gateway |
|--------|----------------------------|
| Claude Code (interactive, headless, Agent SDK) | `ANTHROPIC_BASE_URL=<gateway>` + `ANTHROPIC_AUTH_TOKEN=<virtual key>`; or Bedrock pass-through with `ANTHROPIC_BEDROCK_BASE_URL` + `CLAUDE_CODE_SKIP_BEDROCK_AUTH=1`. Managed setting `allowedProviders` locks it. Personal testing may use a Claude subscription or an Anthropic API key directly (`models.access: claude-subscription` / `anthropic-api`; D-29), or Bedrock directly with the person's own AWS credentials (`models.access: bedrock`; D-42). |
| Copilot CLI | BYOK provider type `anthropic` (Claude) or `openai` (others) pointed at the gateway. D-42 adds no direct-Bedrock route (spike M02 reached `bedrock-mantle` with a per-request Bedrock API key, non-Claude models only; unsupported). |
| Copilot IDE | BYOK custom endpoint (Messages or Chat Completions), or enterprise BYOK registering the gateway as an OpenAI-compatible provider. D-42 adds no direct-Bedrock route (a stored Bedrock API key in a custom endpoint is untested and unsupported). |
| Copilot cloud agent | Not routable (C-02). GitHub-hosted model chosen at dispatch. |
| `model-tasks` MCP | Calls the gateway's OpenAI-compatible endpoint with the caller's agent and change IDs. |

**Gateway bypass (D-29).** `models.access: claude-subscription` and `anthropic-api` are allowed only in
the **lite** profile, for personal testing. They bypass the gateway and its audit, and evidence
records them as such (`modelAccess`). The regulated profile rejects both (config validation from M1,
policy test in M10).

**Bypass warning (D-29, D-42).** In the lite profile, when `models.access` is a bypass mode (`claude-subscription`,
`anthropic-api`, `bedrock`), `harness init` and each `harness run` print one warning on stderr: the mode, that model
calls bypass the gateway so there is no gateway audit, budgets, rate limits, guardrails, region pinning or kill switch, that it is for personal testing only
and the change's evidence records it, and how to use the gateway instead. For `bedrock` it adds that the region rule
holds only for the models `harness run` pins, and that anything else, and any session outside `harness run`, is
advisory. The warning for D-29's modes comes from owner decision 69.

**Direct Bedrock (D-42).** `models.access: bedrock` is a third bypass of the same kind, lite only, for personal
testing: Claude Code (terminal or VS Code extension) calls Bedrock itself with the person's own AWS credentials from
their own session, which the harness never reads, copies or stores. It loses the gateway's audit, budgets,
guardrails and kill switch, carries the bypass warning, is recorded in evidence (`modelAccess: bedrock`) and is
rejected by the regulated profile. It is a Host-mode route (SDD 08 §3): an Actions job has no person's session and
the runner image mounts no home directory (and the Compose runner's egress proxy allows no Bedrock endpoint), so
`harness models access` and `harness run` refuse `bedrock` in GitHub Actions (`GITHUB_ACTIONS=true`) and in the
runner image (the marker the image sets, `HARNESS_RUNNER_VERSION`) and say to use `bedrock-oidc` or the gateway.
Without the gateway, `harness run` keeps the region rule (§2 rule 3) for the models it pins, in every Claude Code
session it starts (`--node` sessions included), through the session's command-line settings, which outrank the
person's user, project and local settings. Cleared means empty in those settings and removed from the session's
environment. It pins the provider (`CLAUDE_CODE_USE_BEDROCK=1`; every other `CLAUDE_CODE_USE_*` switch,
`CLAUDE_CODE_SKIP_BEDROCK_AUTH`, `ANTHROPIC_BASE_URL` and `ANTHROPIC_BEDROCK_BASE_URL` cleared); the Region (`AWS_REGION` and
`ANTHROPIC_SMALL_FAST_MODEL_AWS_REGION` = the register's source Region, `ANTHROPIC_BEDROCK_REGION_PREFIX=eu`); and the
models (`ANTHROPIC_DEFAULT_OPUS_MODEL`, `_SONNET_MODEL` and `_HAIKU_MODEL` set to the `backendModel` of the register's
`claude-code` binding for that tier, `ANTHROPIC_MODEL` and `CLAUDE_CODE_SUBAGENT_MODEL` cleared, and `modelOverrides`
from each `claude-code` binding's `model` to its `backendModel`). It refuses `bedrock` when a `claude-code` binding it
pins is not `provider: bedrock` with an `eu.` `backendModel`, when those bindings differ in `region`, or when
bindings of one tier (opus, sonnet, haiku), or with the same `model`, differ in `backendModel`. Only the
pinned IDs are held to EU geographic profiles; a model the session resolves outside them (a `fallbackModel`, a
`/model` pick) follows Claude Code's own prefix preference, managed settings outrank the pins, and outside
`harness run` (a plain `claude`, the VS Code extension) the rule is advisory (residuals). D-42 opens no Copilot
route: Copilot surfaces keep their register bindings.

## 5. `model-tasks` MCP server

Bounded, non-agentic model calls that any agent can make, using any approved gateway
model (REQ-MDL-006). Typical uses: summarise 500 modules during reverse engineering,
classify rule candidates, extract structured fields.

| Tool | Input | Output |
|------|-------|--------|
| `summarise` | file paths or text, max words, alias | summary with citations kept |
| `classify` | items, labels, alias | label per item + confidence |
| `extract_structured` | text/paths, JSON Schema, alias | validated JSON |
| `compare` | two texts/paths, rubric, alias | differences list |

Rules: inputs are read by the server from paths (not pasted); outputs are validated
against schemas; every call is logged under the calling agent; per-plan budget applies.

## 6. Changing a model

1. Platform team opens a PR editing `governance/models.yaml`.
2. CI runs `harness models validate` and the eval suites for every agent bound to the
   changed alias, on the candidate model (REQ-MDL-004).
3. Results are written into `evalScores`; merge requires passing scores and an approver who is one of the platform
   approvers (the registry's `approvers`, read from the base, DEV-039; D-43; none named, none passes), who is not the
   PR's author, and whose latest decisive review of the PR's head is APPROVED (SDD 10 §4).
4. On release of the harness, `gateway-config` regenerates the gateway config; the
   generator regenerates platform bindings.
