---
id: ADR-0015
title: Committed artifact chain from intent to conformance register
status: Accepted (D-30)
date: 2026-10-24
---

> **Carried from sdlc-harness** (commit `21adf8c`). Binding in this repository. Parts that depend on Claude Code, GitHub Copilot, plugins, devcontainers or hooks are superseded by ADR-0001, ADR-0005 and ADR-0006; `harness <command>` reads `sdlc <command>`. IDs in the text below — ADR numbers, decisions (`D-`), questions (`Q-`), constraints (`C-`), milestones — are sdlc-harness's: read them with the prefix `SH-`.


# ADR-0015 — Committed artifact chain from intent to conformance register

## Context
The harness gates every node and freezes each change's spec. It does not record two things that
squads and auditors need. First, what the originator actually asked for, in their own words, before
engineering rewrites it into requirements. Second, where the delivered change differs from that
request, and what debt was left behind. Handoffs between roles (product owner, analyst, designer,
architect, coders, release, validators) and between squads happen through agents and gates, but
only some of them leave a readable file. Anthropic's AI-Native SDLC Playbook puts a committed
artifact at the end of every stage, and the artifact doubles as the audit trail. Proposal P-001
maps the playbook onto this design.

## Decision
- **Artifact chain.** Each stage of a change ends with a committed file the next stage reads: intent,
  clarifications, specs, `plan.md` with one plan file per build node, diff and tests, verdicts and
  traceability, the conformance register, and the evidence pack (SDD 02 §13). Acceptance is recorded
  outside each file (acceptance record, freeze, verdicts, PR reviews), so accepted bytes never change.
- **Intent.** An originator proposes `intent.md` through an `intent/<slug>` PR; from M5
  requirements-analyst helps in an intent mode (no new agent). A squad product owner's approving
  review accepts it (`intent-accepted`, not a plan node); `harness intent accept` binds that review
  to the file's hash on `harness-state`, and `harness plan create --from-intent` turns one accepted
  intent into one change.
- **Split spec files stay.** `requirements.md` and `sdd.md` remain separate (phases 1–2 unchanged).
- **Implementation plan.** `plan.md` indexes one `plan/<node-id>.md` per build node (files, order,
  risks, proof, departures). `harness plan complete` enforces that it is filled first and that
  departures are recorded; the critic judges the reasons.
- **Conformance and divergence register.** The validator's rows go through
  `harness conformance build`, which refuses unproven `met` rows and missing divergence or debt. A row verified
  by reading code or config is `inspected`, citing the lines read, and is accepted like a divergence (D-50). A
  divergence of the whole change (a toolchain pin, a browser not run) is a `CHANGE/<slug>` row, `diverged`, accepted
  like any other (D-52).
  `conformance-accepted` is checked on the change PR, like `feature-acceptance`: it passes when every
  row is `met`, otherwise it needs a product owner's review, and in the regulated profile a tech
  lead's too, from two people who are not the requester.
- **Chain metadata.** Chain artifacts carry `stage`, `changeId`, `authors` and `upstream` hashes;
  `harness gate verify` rejects any artifact whose upstream changed. Spec files remain under the
  change's freeze; plan and register files are never frozen.
- **Squads.** Cross-squad dependencies are declared (`dependsOn`) and resolved at the consumer's
  freeze; scheduling is unchanged. Release PRs list the accepted divergences of the changes they
  include.

## Consequences
- Every change can be traced from the originator's words to the merged diff, and auditors see the
  divergence and debt the product owner accepted.
- Core schemas change in M03, test-first: gate IDs `intent-accepted` and `conformance-accepted`; new
  schemas `conformance-register`, `artifact-frontmatter` and the intent acceptance record; plan
  field `intent`; freeze inputs from provider repos; per-test results in `traceability`; the
  evidence pack's `conformance` section; profile gate lists.
- The M03 CLI grows `intent`, `plan md`, `chain stamp` and `conformance` commands, `trace build
  --results` and new `gate verify` checks;
  agent prompts change in M05; the generator needs no structural change.
- One more human approval before merge when a change does not fully meet its requirements, by design.
- The playbook's other plays (the spec Concerns section, review policy, learning loop,
  test-integrity hook, eval triggers, rollback runbook, maintenance loop, stage metrics) are not
  adopted by this ADR; they stay in P-001 for later decisions.

## Alternatives considered
- A single `spec.md` replacing `requirements.md` and `sdd.md`. Rejected: it churns frozen phases
  and gates for no gain in traceability.
- A new intake agent. Rejected: requirements-analyst already owns the originator dialogue, and the
  owner asks before agents are added.
- Intent only inside a change. Rejected: intents need acceptance before a change ID, a branch and
  cost exist.
- Divergence recorded only in PR text. Rejected: not machine-checkable, and `gate verify` cannot
  enforce acceptance on it.
