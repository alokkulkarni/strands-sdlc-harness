---
id: ADR-0012
title: An abandoned change's index entry records who abandoned it, why and when
status: Proposed (M04 PR 3; accepted by the owner's merge)
date: 2026-12-16
---

# ADR-0012 — The abandonment record on the index entry

## Context
Carried SH-02 §6 ends a change that never merged with `plan abandon --reason <text>` (sdlc-harness D-58, D-51 here).
On the state branch the change's index entry, `features/<change-id>.json`, gets `status: abandoned` and
`abandonment: {by, reason, at}`. sdlc-harness specified the command but never built it (D-52), so its `feature`
schema, which this repository carries (REQ-STA-004), has the `abandoned` status but no `abandonment` field. An entry
written as the design says would not validate.

REQ-STA-004 says an addition that keeps existing files valid is an ADR. The owner chose (2026-12-16) to add the field
rather than leave out who, why and when.

## Decision
1. The `feature` schema gains an optional `abandonment` object with three required fields: `by`, the caller's GitHub
   login; `reason`, one line of 1–200 characters; and `at`, a date-time. It allows no other field.
2. Nothing else changes. Every existing entry and feature record stays valid, and there is no schema version bump.
3. The differential oracle applies the same addition to the carried JSON Schema in memory, as it does for ADR-0011's
   `smart` profile, so the model and the reference keep accepting exactly the same documents.

## Consequences
- `plan abandon` writes the record on the entry, and `plan status` can show who abandoned the change, when and why.
- An entry abandoned by `plan create`'s rollback (D-52) has no `abandonment`: no person called it, so there is no
  login to record.
- The change branch's own `feature.json` is left as it is (carried SH-02 §6), so it never carries the field.
