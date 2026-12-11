---
id: ADR-0011
title: Lite, regulated and smart profiles, as configuration
status: Accepted (F-001, 2026-12-11)
date: 2026-12-11
extends: sdlc-harness ADR-0011 (carried as docs/adr/carried/SH-ADR-0011-lite-and-regulated-profiles.md)
---

# ADR-0011 — Lite, regulated and smart profiles

## Context
sdlc-harness has two profiles, selected in `.harness/config.yaml`:
- **lite**: a single team;
- **regulated**: attestation, full evidence, hash-chained audit shipping, stricter thresholds and blocking
  model-review dates.

The regulated profile was an overlay plugin (carried SH-ADR-0011). This harness has no plugins (ADR-0001), and the
owner added a third profile (D-20), **smart**. In smart, Strands' risk classifier looks at the tool calls that lite and
regulated pause for a person. The M01 spike found that the classifier only flags calls, never denies them (S-18),
and the owner decided that a flagged call goes to a person (D-24), so in smart fewer calls wait, but some do. D-21
lets lite and smart, but not regulated, run on private repositories without branch protection. Asked how smart's gates relate to lite's, the owner answered in
review on 2026-12-11: they are the same.

## Decision
1. Three profiles, each a file in `definitions/profiles/` (carried REQ-GOV-001 as changed). Each sets required gates,
   thresholds, evidence, audit shipping, merge policy and who decides the calls that need a decision beyond the rules
   (policy step 4, ADR-0005). `.harness/config.yaml` selects one per repository.

   | | lite | regulated | smart |
   |-|------|-----------|-------|
   | Gates, thresholds, evidence | lite set | regulated set (attestation, full evidence, audit shipping, model-review dates) | lite set |
   | Merge policy | person's approving review of each PR's head, through `merge_request`; on a private repository without branch protection, by a listed approver who is not the requester | the same, plus branch protection and an approver who is not the requester | as lite |
   | Step-4 tool calls | a person in the console (REQ-POL-005) | a person in the console, not the run's requester (REQ-APR-004) | the classifier, `harness/policy-classifier` through the gateway; a call it flags goes to a person in the console (REQ-POL-010, D-24) |
   | Private repository without branch protection | allowed: the harness enforces gates (REQ-APR-005) | refused | allowed: the harness enforces gates (REQ-APR-005) |

2. In every profile the approvals of record are GitHub reviews (D-05, ADR-0004), and the classifier never approves a
   gate: it decides tool calls only.
3. In the smart profile our plugin calls the classifier directly as step 4; the harness's `interventions` stay unset
   (M01 S-18). The classifier runs after fail-closed, Cedar and the stateful rules, its failures deny, and a call it
   flags pauses for a person with the approval bound to the call's digest (ADR-0005, D-24). It sees only the
   structured call inside the untrusted-data envelope, never the agent's conversation, and its evals include injection cases aimed at it (SDD §9.4).
4. The overlay plugin of carried SH-ADR-0011 is superseded: profiles are configuration loaded with the definitions
   at a pinned commit (ADR-0008), and changing one is a reviewed PR (REQ-POL-008).

## Consequences
- One harness serves three levels of control; moving between profiles is a configuration PR.
- Smart removes the wait for a person on the step-4 calls the classifier does not flag. Teams accept its judgement
  on those, bounded by the deterministic steps before it and audited; flagged calls still need a person, so a smart
  team needs an approver on call (D-24).
- Regulated keeps a person on every step-4 call and GitHub's enforcement of every merge.
- Smart has no gates of its own; if it ever needs them, that is a change to this ADR.

## Alternatives considered
- Smart with regulated's gates and evidence — not chosen: the owner set smart's gates to lite's, and D-21 already
  groups smart with lite.
- A classifier as an optional switch in lite — not chosen: D-20 makes it a profile, so the choice is explicit per
  repository and appears in each change's evidence.
