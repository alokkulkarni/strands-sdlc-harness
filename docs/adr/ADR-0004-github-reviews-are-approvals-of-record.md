---
id: ADR-0004
title: GitHub reviews are the approvals of record; the console mirrors them
status: Proposed (freeze in M02)
date: 2026-12-11
---

# ADR-0004 — GitHub reviews are the approvals of record

## Context
Spec freeze, PR merges and releases need named human approval, enforced even if the harness is bypassed. The
owner chose GitHub reviews for this, with the console showing them (D-05). Separately, the runtime can pause a
single tool call for a person (Strands interrupts).

## Decision
- Approvals of record are GitHub reviews and environment approvals; branch protection and CODEOWNERS enforce them.
- The console lists pending and given approvals and links to them. It never records a gate approval.
- Approving a paused tool call in the console is an operational decision, recorded in the run's audit chain
  (REQ-POL-005, REQ-POL-007). It is never a gate.
- Agents act under the squad's GitHub App identity and can never write a review; people approve under their own.
- Branch protection and CODEOWNERS are required on every onboarded repository, in every profile (P-05, proposed);
  sdlc-harness's fallback for repositories without them (its REQ-GOV-008) is withdrawn.
- Configuration PRs on this repository are opened by a separate GitHub App; a required check refuses an approval by
  the person who proposed the change (REQ-POL-008).

## Consequences
- Separation of duties is enforced by GitHub, not only by the harness.
- Approvers work in two places (GitHub for gates, the console for tool calls); the inbox joins them in one list.
