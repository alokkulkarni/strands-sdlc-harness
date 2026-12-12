---
name: clarify-requirements
description: Phase 0 of a harness change — find what is ambiguous in a request and the code, ask targeted numbered questions, and record them in the change's clarifications.md in the exact format harness gate verify checks. Use before any requirements or spec are written.
---

# Clarify requirements (Phase 0)

Nothing is specified until the open questions are answered or explicitly waived. The orchestrator owns
this phase; the requirements analyst uses the same checklist when it finds new gaps.

## 1. Find what is ambiguous

Read the request (or Jira feature) and the code it touches. Check each of these and ask only what you
cannot settle from the repository:

- **Data**: entities, fields, units, ranges, time zones, retention, where data comes from.
- **Contracts**: APIs called or exposed, their versions, limits (pagination, rate, history windows).
- **Rules**: calculations, thresholds, permissions, what "done" means for the user.
- **Edge cases**: empty, missing, partial, very large, concurrent, failing dependencies.
- **Non-functional**: performance, accessibility, security, privacy, supported platforms.

Ask three to ten questions. One question per decision; offer the options you see as (a), (b), (c) and
say which you recommend and why. Never answer your own question, and never write requirements or a spec
in this phase.

## 2. Write `clarifications.md` — the only accepted format

The file is `.harness/changes/<change-id>/clarifications.md` (the change ID is in `harness plan status`).
Every question is a level-2 heading `## Q<n>. <question>` — two `#`, the letter `Q`, the number, a
full stop — followed by its context and exactly one decision line:

```markdown
# Clarifications — CHG-0001

## Q1. Where does the user → team mapping come from?

The seats API has no team field. (a) GitHub Teams, (b) a mapping file, (c) another source.
Recommended: (a), because the dashboard already reads the org.

**Answer:** GitHub Teams, all of them.

## Q2. Is CSV export in scope?

**Waived:** @product-owner — not needed for the first release.
```

- Unanswered questions keep an empty `**Answer:**` line until the answer arrives.
- `**Waived:** <who> — <why>` records a question the product owner chose not to answer.
- Only the person writes an answer or a waiver (you copy their reply, in their words). Never fill one in
  yourself or in their name; a question the request already settles is not asked, and a question once
  written stays until the person answers or waives it.
- Use only these headings for questions. `harness gate verify` reports a question heading in another
  style or level (`### Q1 — …`, `## Q2: …`) as "not in the ## Q<n>. format"; questions written as
  numbered lists or plain lines are not seen at all, so they would go unanswered. Code blocks are ignored.

## 3. Close the phase

These steps are the orchestrator's: it claims the clarify node and records the gate. A requirements analyst returns
its questions to the orchestrator instead.

0. You claimed the clarify node when the change began: `harness plan claim <clarify node> --run-id <id>`
   (`N01-clarify` in greenfield plans; `harness plan status` lists the nodes).
1. Stop and present the questions; wait for answers (for Jira features they arrive through
   `harness feature sync`). Write each answer on its `**Answer:**` line, in the person's words.
   There is always at least one question: when nothing is ambiguous, ask the requester to confirm your
   reading (where the change goes, what done looks like). `harness gate verify` refuses a file with none.
2. When every question is answered or waived, record the attestation on your own node:

   Write `{"verdict":"pass","reviewer":{"kind":"tool","id":"orchestrator"},"findings":[]}` with your Write tool to
   `.harness/tmp/<clarify node>-record-input.json` (record once, the real attestation, never one to test the form), then:

   ```bash
   harness gate record --node <clarify node> --gate clarified < .harness/tmp/<clarify node>-record-input.json
   harness gate verify --gate clarified   # fix what it reports first
   harness plan complete <clarify node>
   ```

3. `harness gate verify --gate clarified` re-checks the file at any time.
