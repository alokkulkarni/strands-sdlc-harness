---
id: ADR-0004
title: GitHub reviews are the approvals of record; the console mirrors them
status: Accepted (F-001, 2026-12-11; amended under F-003, D-48)
date: 2026-12-11
---

# ADR-0004 — GitHub reviews are the approvals of record

## Context
Spec freeze, PR merges and releases need named human approval, enforced even if the harness is bypassed. The
owner chose GitHub reviews for this, with the console showing them (D-05). Separately, the runtime can pause a
single tool call for a person (Strands interrupts). Public repositories have branch protection; private ones do not
(D-21).

## Decision
- Approvals of record are GitHub reviews and environment approvals, in every profile (D-05, D-20). Branch protection
  and CODEOWNERS enforce them where a repository has them.
- The console lists pending and given approvals and links to them. It never records a gate approval.
- Approving a paused tool call is an operational decision, never a gate, whoever decides it: a person in the console
  in lite and regulated, the classifier in smart (ADR-0011). It is recorded in the run's audit chain (REQ-POL-005,
  REQ-POL-007, REQ-POL-010).
- Agents act under the squad's GitHub App identity and can never write a review; people approve under their own.
- Branch protection and CODEOWNERS are required on every onboarded repository (P-05, accepted by D-12). sdlc-harness's
  lite rule that a PR author's "Approved" comment counts stays withdrawn, because agents author PRs as the squad App.
- **Exception for private repositories (D-21, REQ-APR-005).** A private repository without branch protection is
  accepted in the lite and smart profiles, and the harness then enforces the gates itself, as sdlc-harness's fallback
  did (carried REQ-GOV-008). A public repository without branch protection is refused in every profile. In
  `harness-fallback` mode (D-48):
  - Agents merge only through `merge_request`, which runs `gate_verify` first and requires approving reviews of the
    head commit by people the squad file lists as approvers, never the change's requester (carried REQ-GOV-008).
  - Deploys wait for a gate-verify job.
  - `sdlc init` records the mode in config and in each change's evidence.
- The regulated profile refuses a repository without branch protection: `sdlc init` stops, and `gate_verify` fails a
  regulated change there.
- Configuration PRs on this repository are opened by a separate GitHub App; a required check refuses an approval by
  the person who proposed the change (REQ-POL-008).

## Consequences
- On a protected repository, separation of duties is enforced by GitHub, not only by the harness.
- On a private repository in `harness-fallback` mode, separation of duties still holds for agents, which can merge
  only through `merge_request` and cannot review. Nothing stops a person with write access from merging directly on
  GitHub, and the evidence records the mode so reviewers see that. Teams that need GitHub's enforcement use a
  protected repository or the regulated profile.
- Approvers work in two places (GitHub for gates, the console for tool calls in lite and regulated); the inbox joins
  them in one list.

## Alternatives considered
- Require branch protection everywhere (P-05 as first proposed) — amended by D-21: private repositories without it
  are in scope for lite and smart.
- Accept a PR author's "Approved" comment (sdlc-harness lite) — rejected: the author is the squad App, so an agent
  could approve itself.
