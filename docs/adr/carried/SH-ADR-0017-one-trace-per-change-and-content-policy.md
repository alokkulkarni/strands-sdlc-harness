---
id: ADR-0017
title: One trace per change in the existing records; hashes and pointers, never content
status: Proposed (D-46; Accepted at the HARNESS-SPEC-014 freeze)
date: 2026-11-09
---

> **Carried from sdlc-harness** (commit `21adf8c`). Binding in this repository. Parts that depend on Claude Code, GitHub Copilot, plugins, devcontainers or hooks are superseded by ADR-0001, ADR-0005 and ADR-0006; `harness <command>` reads `sdlc <command>`. IDs in the text below — ADR numbers, decisions (`D-`), questions (`Q-`), constraints (`C-`), milestones — are sdlc-harness's: read them with the prefix `SH-`.


# ADR-0017 — One trace per change in the existing records; hashes and pointers, never content

## Context
The owner (2026-11-09) uses a trace that links the user request, the agent plan, model versions, prompts, retrieved
sources, policy decisions, tool calls, identities, latency, tokens and cost, errors and the final outcome, and asked
that the harness give one. NFR-002 asks for OpenTelemetry from the CLI, hooks and gateway, but no requirement says
what a change's trace holds or how its parts join. What exists (checked in the code at `f21800b9`, SDD 10 §9):

- the hook audit log (D-38 (30)) writes records on `PostToolUse`, `SubagentStart` and `SubagentStop` only, so a denied
  or failed tool call leaves no record, and a record has no duration, error, model or tokens;
- CLI and hook spans each start their own trace unless the caller's environment carries `TRACEPARENT`; nothing
  records a trace ID;
- the run record (`runs/<run-id>.json`, SDD 02 §2) has a schema and no writer (DEV-172), so the evidence pack's
  `models[]` is always empty and its `costUsd` is never written, although REQ-GOV-003 and SDD 10 §2 list them;
- the gateway renders no OpenTelemetry callback; spend is read back by tag (`change:<platform>/<CHG>`), and no node
  tag is sent (DEV-094);
- the bypass routes (D-29, D-42) have no gateway, so only Claude Code itself sees each model request.

Two constraints are frozen: D-38 keeps tool inputs and denial reasons out of every record and span, and REQ-MCP-005
keeps tokens out of model context.

## Decision
1. **One trace per change.** A W3C trace ID is minted when the change is created (`harness plan create`, `feature
   start`, `feature intake`; `harness intent new` writes one into the intent, which the change then takes) and kept in
   `plan.json` (`trace.traceId`). Spans: change → phase → node run → agent run → tool call and gate verdict.
   An orchestrator session `harness run` starts is a span under the change. Model calls are not harness spans: they
   join as the gateway's spans and spend rows or the client's own events. Span IDs are derived (the first 16 hex of
   SHA-256 over the trace ID, the span kind and the record's own ID: the phase, the node and run ID, the squad
   session, the agent run ID, the tool-use ID), so any machine computes the same parent without coordination. The
   hooks and the CLI read the trace ID from the change's plan, which they already resolve from the branch, not from
   the environment; an environment `TRACEPARENT` only names a parent span, and one whose trace ID differs from the
   plan's is ignored and counted. `harness run` exports `TRACEPARENT` for the hooks and `harness` commands its sessions
   run; Claude Code itself reads it only with beta tracing, which the harness does not enable.
2. **The existing records are the store.** No second store: the audit chains gain the trace and span IDs and the
   missing fields (every guard denial on `PreToolUse`, `PostToolUseFailure`, durations, pointers, the models an agent
   run used); the run record, already in the design, becomes the committed per-node-run summary written by
   `harness plan complete`, `harness plan release` and an expired lease's next `plan claim`; the evidence pack gets a
   trace summary built from the run records. The gateway's spend log and the clients' OpenTelemetry are joined by
   trace ID (a `trace:<id>` tag on every gateway call, resource attributes on the clients' events, a `traceparent`
   header from `model-tasks`). OTLP export happens only where an endpoint is configured, as today. A field a route cannot
   give is recorded as unavailable with the route, never left blank, so a reader can tell "none" from "not seen".
3. **Content policy: hashes, sizes and pointers (owner decision 102, 2026-11-09).** Records hold no content. A prompt is the agent definition's ID,
   plugin version and the SHA-256 of its rendered file, plus the SHA-256 of the task prompt (the `Agent` call's
   input, already hashed today). A retrieved source is a pointer with a hash: path, commit and line range for a file;
   Jira key; MCP server, tool and resource ID; a URL without its query string; each with the SHA-256 of what was read.
   A pointer field that matches a `deny-secrets` pattern (a webhook URL path, a file name holding a key) is replaced by
   its SHA-256. An identity is a login or an ID (GitHub login, squad session, gateway team), never a token. Guard decisions carry
   the hook's ID and decision, never the reason text. Every content option of the clients' and the gateway's
   telemetry is off: Claude Code's `OTEL_LOG_USER_PROMPTS`, `OTEL_LOG_TOOL_DETAILS`, `OTEL_LOG_ASSISTANT_RESPONSES`,
   `OTEL_LOG_RAW_API_BODIES`, `OTEL_LOG_TOOL_CONTENT`; Copilot's content capture; LiteLLM's message logging
   (`turn_off_message_logging: true` whenever its callback is on, since its OpenTelemetry exports messages by default).
   Claude Code reads its content variables from user and managed settings too, which outrank the environment, so the
   managed-settings templates pin them off and `harness run` refuses to enable the export while the person's user
   settings turn one on.
4. **Full text is a local opt-in (owner decision 102).** `trace.content: local` copies the session transcripts the clients already keep
   into `.harness/tmp/trace-content/` (git-ignored) on the person's own machine (Copilot's content only while no OTLP
   endpoint is configured), each scanned with the `deny-secrets` patterns before it is written (a copy with a match is
   not written, and counted), and deletes, at each write, copies older than
   `trace.retentionDays` (default 14, owner decision 113). It is never exported, committed or shipped. The regulated profile
   refuses it (owner decision 113);
   there, prompts and responses are kept only where SDD 04 §4 already keeps them (the gateway's audit, per its
   retention policy), which this ADR does not change (owner decision 107).

## Consequences
- D-38 (30) changes on purpose: the tool input of a read tool is no longer only hashed, because its pointer (path,
  line range, resource ID, URL without query) is recorded beside the hash. A pointer is not content. Bash command
  lines, write tools' inputs and every other input stay hash-only. D-38's residual "a denied or failed tool call has
  no audit record" closes: Claude Code sends `PostToolUseFailure` and Copilot `postToolUseFailure` (without a
  duration or tool-use ID: residual).
- The rule the hook spans follow since M07, that a span never carries a tool's input or a reason, is kept, extended to
  the new records and frozen in SDD 10 §9.4.
- REQ-MCP-005 is kept: no record holds a token or content an agent could read.
- D-29 and D-42 are unchanged: the bypass routes keep their warning and their `modelAccess` record; the trace records
  what those routes can give (the client's own telemetry and session result) and marks the rest unavailable.
- NFR-008 (the models' region pinning) is unaffected. Trace data stays in the repository, on the person's machine or in
  the organisation's own collector; nothing is exported unless an endpoint is configured.
- The audit log stays a local, git-ignored buffer until shipped (D-38 (29)); the committed run records carry each run's
  summary to the PR, so a reviewer on another machine sees the trace's shape, and the detail where the chains are.
- `harness audit trace` reads one change's trace; there is no dashboard. Organisations that want one point their
  collector at it.

## Alternatives
- **A separate trace store** (a trace database, or a JSONL file per change beside the audit log): rejected, because
  it duplicates the hash-chained audit records and the run records already in the design.
- **Full prompts and responses in the trace by default**: rejected; it breaks D-38 and would carry secrets and
  personal data into committed and shipped records.
- **Trace ID only from `TRACEPARENT`**: rejected; interactive Claude Code sessions ignore an inbound `TRACEPARENT`
  and an environment variable is outsider-writable, so the plan is the source.
- **A hosted tracing product as the reader**: out of scope (no dashboard); OTLP export already lets an organisation use
  one.
