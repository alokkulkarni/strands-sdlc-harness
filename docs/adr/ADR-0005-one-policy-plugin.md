---
id: ADR-0005
title: One policy plugin — Cedar for static permissions, Python rules for stateful ones
status: Proposed (freeze in M02)
date: 2026-12-11
---

# ADR-0005 — One policy plugin

## Context
sdlc-harness enforces its rules in hooks that run as separate processes and parse each tool's payload. In Strands,
a plugin's hook on `BeforeToolCallEvent` can cancel a call (`cancel_tool`) or pause it for a person
(`event.interrupt`), and `AfterInvocationEvent.resume` can send the agent back to work instead of stopping. The
harness's own `interventions` option accepts presets, natural-language policies, a Cedar file or handlers.
Dogwood (history-aware Cedar) is documented as experimental, with history held only in memory.

## Decision
`sdlc_policy` provides one policy engine, free of Strands types; `sdlc_runtime` adapts it into one Strands plugin
attached to every node agent (REQ-RUN-001). For each tool call, in order:
1. **Fail closed**: any error, missing bundle or time-budget overrun denies (REQ-POL-006).
2. **Static permissions**: evaluate the compiled Cedar bundle (REQ-POL-002). Default deny.
3. **Stateful rules**: the ported sdlc-harness rules, in Python, reading `.harness/` state (REQ-POL-003),
   including the run and plan budgets (REQ-RUN-013) and secret patterns in written content and in each `commit`'s
   staged diff.
4. **People**: calls that need a person pause with an interrupt (REQ-POL-005).
5. **Audit**: record the decision and the rule or person that made it (REQ-POL-007).

After each invocation the plugin applies the stop rules with a bounded `resume` (REQ-POL-004).

Not used: natural-language and `"smart"` interventions (not deterministic), Dogwood (experimental, in-memory
history; our history-aware rules read git state instead).

## Consequences
- One place decides and audits every call; rules are deterministic and unit-testable.
- Parity with sdlc-harness is shown by porting each hook's test cases.
- The engine can be tested without Strands; the adapter is thin and covered by the runtime's tests.
- Whether the plugin evaluates Cedar itself or composes the harness's Cedar intervention is settled by the M01
  spike; either way there is one decision and one audit record per call.
