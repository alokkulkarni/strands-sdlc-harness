---
id: ADR-0005
title: One policy plugin — Cedar for static permissions, Python rules for stateful ones
status: Accepted (F-001, 2026-12-11)
date: 2026-12-11
---

# ADR-0005 — One policy plugin

## Context
sdlc-harness enforces its rules in hooks that run as separate processes and parse each tool's payload. In Strands,
a plugin's hook on `BeforeToolCallEvent` can cancel a call (`cancel_tool`) or pause it for a person
(`event.interrupt`), and `AfterInvocationEvent.resume` can send the agent back to work instead of stopping. The
harness's own `interventions` option accepts presets, natural-language policies, a Cedar file or handlers; one preset
is a risk classifier (`"smart"`). Dogwood (history-aware Cedar) is documented as experimental, with history held only
in memory. The owner added a smart profile in which that classifier decides instead of a person (D-20), and kept the
harness defaults on, so the generalist, programmatic tool calling and background tasks also make tool calls (D-13).
The M01 spike found that the classifier in `strands-agents` 1.69 never denies: it only flags a call for a person
(S-18). The owner then decided that in smart a flagged call goes to a person (D-24).

## Decision
`sdlc_policy` provides one policy engine, free of Strands types; `sdlc_runtime` adapts it into one Strands plugin
attached to every node agent (REQ-RUN-001). For each tool call, whoever makes it — the agent, its generalist
subagent, programmatic tool calling or a background task — in order:
1. **Fail closed**: any error, missing bundle or time-budget overrun denies (REQ-POL-006).
2. **Static permissions**: evaluate the compiled Cedar bundle (REQ-POL-002). Default deny.
3. **Stateful rules**: the ported sdlc-harness rules, in Python, reading `.harness/` state (REQ-POL-003),
   including the run and plan budgets (REQ-RUN-013) and secret patterns in written content and in each `commit`'s
   staged diff.
4. **Calls that need a decision beyond the rules**, by profile (D-20, ADR-0011):
   - In lite and regulated, a person decides: the call pauses with an interrupt (REQ-POL-005).
   - In smart, the classifier looks first, with the model alias `harness/policy-classifier` through the gateway
     (REQ-POL-010). A call it does not flag goes ahead; a call it flags pauses for a person as in lite, with the
     approval bound to the call's digest (D-24). It sees only calls that passed steps 1–3, so it can never turn a
     deny into an allow. Its error, timeout or unparseable answer denies.
5. **Audit**: record the decision and the rule, person or classifier that made it (REQ-POL-007).

After each tool call the plugin marks the result as untrusted data before the model sees it (REQ-POL-009, ADR-0010).
After each invocation it applies the stop rules with a bounded `resume` (REQ-POL-004).

Still not used:
- Natural-language interventions: not deterministic, and nothing they add is needed.
- The harness's Cedar intervention as a second policy: there is one bundle and one decision.
- Dogwood: experimental, with history held in memory; our history-aware rules read git state instead.

The classifier is used only at step 4 and only in the smart profile.

## Consequences
- One place decides and audits every call; steps 1–3 are deterministic and unit-testable.
- Smart trades a person's judgement for the classifier's on the step-4 calls it does not flag; flagged calls still
  wait for a person. Steps 1–3 bound it, its failures deny, and its decisions are audited with their model and
  reason.
- Parity with sdlc-harness is shown by porting each hook's test cases.
- The engine can be tested without Strands; the adapter is thin and covered by the runtime's tests.
- The M01 spike settled both open points, with one decision and one audit record per call:
  - the plugin evaluates Cedar itself, with the bundle parsed once (p95 0.27 ms for 480 policies; the harness's
    Cedar intervention re-parses on every call, p95 6.8 ms), and every request carries every context key, because
    a `forbid` reading a missing key is skipped silently (S-07);
  - the plugin calls the classifier itself as step 4, passing it the call already wrapped as data, and the
    harness's `interventions` stay unset (S-18).
