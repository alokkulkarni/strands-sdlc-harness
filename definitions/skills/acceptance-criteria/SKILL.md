---
name: acceptance-criteria
description: Write requirements.md for a harness change — requirement IDs, testable acceptance criteria in Given/When/Then, error and edge coverage — in the exact layout harness trace build and conformance build read. Use when writing or reviewing requirements.
---

# Acceptance criteria

`docs/specs/<change-id>/requirements.md` is the contract every later stage checks against: tests name
its IDs, `harness trace build` maps them to tests and code, and `harness conformance build` needs one row
for each requirement and criterion. Write it so a machine can read it.

## Layout the harness reads

```markdown
# Requirements — CHG-0001

## REQ-SEAT-001 Seat trend per team

Team leads see how Copilot seat use changes over time.

- AC-1: Given a team with seats, when I open the dashboard, then I see its 90-day seat trend.
- AC-2: Given a team without seats, when I open the dashboard, then I see an empty-state message.

## REQ-SEAT-002 Export

- AC-1: Given a trend on screen, when I choose Export, then a CSV with one row per day downloads.
```

- **A requirement starts at a heading** whose text begins with its ID: `## REQ-<AREA>-<NNN> <title>`
  (`<AREA>` in capitals, `<NNN>` three or more digits; `NFR-<NNN>` for non-functional ones). A table row
  whose first cell is the ID, or a line `REQ-…: …` that is not a bullet, also works; headings are
  clearest. It ends at the next heading of the same or a higher level.
- **Acceptance criteria are lines starting with `AC-<n>`** under it — bullets, numbers and checkboxes
  are fine (`- AC-1: …`, `1. AC-2: …`). Number them from 1 within each requirement; the harness qualifies
  them as `REQ-SEAT-001/AC-1`.
- A requirement with no `AC-` lines is its own single criterion — avoid that: give every requirement at
  least one AC.

## Writing good criteria

- One behaviour per AC, in Given / When / Then, observable from outside (UI, API, file, log).
- Cover the error and edge cases from `clarifications.md`: empty, missing, invalid, too large,
  unauthorised, dependency down.
- No implementation: say what, not how. Numbers have units.
- Every answer in `clarifications.md` lands in some AC or is explicitly out of scope.

## How the IDs are used next

Tests name the AC they prove (`it("REQ-SEAT-001 AC-1 shows the 90-day trend", …)` or a comment
`// REQ-SEAT-001 AC-1` just above); see the `spec-traceability` skill.
