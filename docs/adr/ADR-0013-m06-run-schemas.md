---
id: ADR-0013
title: The schemas M06's Strands run needs — agent schema version 2, the strands executor, the agent run's record, the change's trace, a repository's toolchain
status: Proposed (M06 spec PR; accepted by the owner's merge)
date: 2026-12-23 (decisions 6 and 7 and the content rule added 2026-12-25)
---

# ADR-0013 — The schemas of M06's Strands run

## Context
M06 runs one node end to end on Strands (plan M06). The schemas carried from sdlc-harness (REQ-STA-004) and changed
in M03–M05 cannot yet hold what that run writes:

- **Agents.** The agent definitions still have `isolation` and `executors`, which chose a Claude Code or Copilot
  executor and its isolation. Here every node run is isolated (REQ-RUN-008), and D-42 removes both in M06 with the
  prompt rewrite. Each agent must also set a turn limit and a tool-call limit (D-56, REQ-RUN-017), which the carried
  schema has no place for. Removing fields breaks existing files.
- **Executor.** A plan node's claim requires an `executor`, and the run record, the evidence pack and `config.yaml`
  name executors too. Every value is a Claude Code or Copilot client, or `macos-host`, so the worker has no true
  value to write.
- **The agent run.** Run record version 2 (D-52, D-67) holds only the node run's fields the plan write fills. SDD §8
  and §12 add the alias and model, the definitions commit, the Strands version, the policy bundle, spend and the trace
  and span IDs; D-55 adds the route and D-56 the `paused-limit` status. A route's fallback can serve a second model
  within one run (SDD §12).
- **The plan.** A node paused at a limit, and the limits a person raises to resume it, have no fields.
- **The register.** D-55's opt-in, `bindings.strands.stepDown`, is not in the version 2 register.
- **The change's trace.** Carried REQ-OBS-001 mints one trace ID per change at `plan create` and keeps it in
  `plan.json` as `trace.traceId`, but the carried plan schema has no such field and sdlc-harness `21adf8c` never
  wrote it, so each of a change's runs would start a trace of its own.
- **A repository's toolchain.** The runner image carries one JDK and one build tool by default, and `platform.yaml`
  names only a repository's stacks: a JVM repository on another JDK, or on Gradle, cannot say so.

REQ-STA-004 and D-45: a change that breaks existing files is an ADR and a version bump; an addition that keeps them
valid is an ADR. The owner chose the shapes on 2026-12-23 (D-61…D-64) and 2026-12-25 (D-70, D-71).

## Decision
1. **Agent definitions, schema version 2** (D-62, breaking). Each file starts with `schemaVersion: 2`; a file
   without it is refused. `isolation` and `executors` are removed. `limits: {maxTurns, maxToolCalls}` is required,
   both integers of at least 1, nothing else, at the role's starting values of SDD §6.7. There is no macOS field: a
   node whose repository's `stacks` (in `platform.yaml`) include `swift` runs on a macOS build host, every other node
   in the hardened container. The stacks come only from `platform.yaml`, so a single repository needs one to reach
   a build host. So every node of a swift repository runs on a build host, and the iOS build of a
   react-native or flutter repository runs in a swift repository or the product's own CI (the owner's choice, D-62).
   The agent's own `version` keeps its meaning.
2. **The `strands` executor** (D-61, addition). `strands` joins every executor enum: a plan node's `executor` and its
   claim's, the run record's `executor`, the evidence pack's plan nodes and `config.yaml`'s `executors`.
3. **The agent run's fields** (D-63, addition). The version 2 run record gains, all optional:
   - `model: {alias, route}`: the alias the agent names and the route the run used, one of the five task routes or
     `harness/economy`; or `model: {alias, pin}` for a pinned run (D-28, `harness/pin/<model>`), never both;
   - `served`: one entry per model served, `{provider, model, calls, inputTokens, outputTokens, cacheReadTokens?,
     costUsd}`, empty when no call was served;
   - `spend: {costUsd, source: "tally"}`: the runtime's tally, priced at the served model (D-33); other sources can
     be added later without a break;
   - `definitionsCommit` (40 hex), `strandsVersion` (x.y.z), `policyBundle` (SHA-256 hex), `traceId` (32 hex) and
     `spanId` (16 hex);
   - the status `paused-limit`, with `pausedReason` (`turn-limit` or `tool-call-limit`), required with that status
     and refused with any other.
4. **The plan node** (D-63, addition). The node's status gains `paused-limit`, with `pausedReason` under the same rule,
   and the node gains `limits: {maxTurns?, maxToolCalls?}` with at least one entry, which overrides its agent's.
5. **The register** (D-55, D-64, addition). `bindings.strands.stepDown` is an optional boolean. `true` is refused on
   `harness/critic`, `harness/validator`, `harness/security`, `harness/policy-classifier`, `harness/orchestrator` and
   `harness/release`, and on every alias whose route is `harness/fast`, `harness/bounded` or
   `harness/policy-classifier`. `harness/economy` stays out of `route`: it is only a step-down target. The economy
   score is `governance.evalScores.economy`, which the register already allows.
6. **The change's trace** (D-70, addition). The plan gains `trace: {traceId}`, 32 lowercase hex and not all zero,
   nothing else. `plan create` mints it at random. A plan without one gets one at its next plan write, derived from
   the change ID (the first 32 hex of SHA-256 over `trace|<changeId>`), so two writers that backfill the same plan on
   different branches write the same ID (*author's reading*). No write changes an ID already there. Every run
   record, audit record and gateway call of the change carries it, and the exported spans keep no content (D-72).
7. **A repository's toolchain** (D-71, addition). Each repository in `platform.yaml` may name
   `toolchains: {java: {version, build?}}`: `version` one of the JDKs the runner image carries, 17, 21 or 25 (the
   current Temurin LTS releases, *author's reading*: the owner asked for a choice of version with 21 as the
   default), and
   `build` `maven` or `gradle` (absent: `maven`). `toolchains` needs at least one entry, and `java` is refused on a
   repository whose `stacks` include neither `java` nor `kotlin`. Without it a node runs on the image's default,
   Temurin 21 with Maven. Other stacks' toolchains join as additions when their images do.
8. **The oracle.** The differential oracle applies each change to the carried JSON Schemas in memory, as it does for
   ADR-0011 and ADR-0012, so the models and the reference keep accepting exactly the same documents.

## Consequences
- All 28 agent files move to version 2 in the same change, and every agent starts at its role's limits. A definitions
  repository at version 1 must be migrated before it loads; the loader names `schemaVersion` in its refusal.
- The evidence pack's plan nodes take `paused-limit` too: the pack copies the status of every node with a claim or a
  pinned executor, so a pinned node paused at a limit can reach it.
- Carried plans, run records, evidence and configuration stay valid; their executor values are still accepted.
- A plan node keeps its carried `isolation`, which three-level plans check. `plan extend` derives it from the
  agent's role: `worktree` for a coder or tester, `none` otherwise, which is what every agent file said before
  (*author's reading*, D-62).
- A plan written before D-70 has no trace until its next plan write; its earlier runs' records carry none and stay
  valid. The worker writes the plan's ID into each run record, so a run record's `traceId` is checked against its
  plan in the worker's tests, not by the run-record schema.
- The runner image carries every JDK `toolchains.java.version` allows, with Maven and Gradle, and the worker puts
  the repository's JDK and build tool on the run container's `JAVA_HOME` and `PATH`. M06's exit run has no shell, so
  nothing in M06 runs a build: a repository's wrapper (`mvnw`, `gradlew`), the hosts it downloads from on the egress
  allowlist, and a check that `build` matches the wrapper the repository has, come with M10's build nodes.
- Operation keys (REQ-RUN-015) are not added here: M07 builds the idempotent typed tools, and adding the field then
  keeps every record valid.
- The prompt rewrite (REQ-RUN-014) and the worker that writes these fields are M06's build; this ADR changes only the
  schemas, the agent frontmatter and the decisions behind them.
