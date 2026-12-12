---
name: implementation-plan
description: The implementation plan of a harness change — harness plan md, the docs/specs/<change-id>/plan/<node-id>.md file each build node fills before its first commit (Files, Order, Risks, Proof, Departures), the Harness-Node commit trailer, and what harness plan complete checks. Use as the orchestrator, a stack coder or the critic.
---

# Implementation plan

After `harness plan extend`, and before any build node is claimed, the orchestrator runs `harness plan md` (with
`--agent orchestrator --run-id <id>`) and commits what it wrote: `docs/specs/<change-id>/plan.md`, an index of the
build nodes, and one `docs/specs/<change-id>/plan/<node-id>.md` per build node. `harness plan claim` refuses a build
node whose plan file is not committed yet. Re-running `plan md` never touches a file a coder has written.

## A coder's plan file

Your plan file is `docs/specs/<change-id>/plan/<node-id>.md`, the one `plan md` wrote, and no other path: never a
`plan/` folder at the repository root. If it is missing, report that and stop.

Fill these sections **before any commit in your node** (yours or your QA agent's):

```markdown
## Files

- `web/src/SeatTrend.tsx`
- `web/src/api/`            ← a directory ends with /

## Order

1. API client for the seats endpoint
2. SeatTrend component with empty state

## Risks

Teams with no seats; the API's 28-day window.

## Proof

web/src/SeatTrend.test.tsx (REQ-SEAT-001 AC-1, AC-2); critic-verdict

## Departures

- `web/src/hooks.ts`: a shared hook the plan missed
```

- **Files** lists paths as list items, one per line; no globs.
- **Departures** names, with the reason, every file you changed that Files does not list and every
  listed file you did not change. One item may name several paths before its reason, each in backticks:
  ``- `a`, `b` and `c`: why``. Only that leading list counts: a path in the reason, or in a parenthesis after
  the list, is not departed.

## Commits

End every commit message with a trailer naming your node, as its last paragraph:

```text
feat(web): seat trend per team

Harness-Node: N06-build-react
```

Write the message out with `-m`, one `-m` per paragraph, the trailer the last (the hooks refuse a message the shell
computes, such as `-m "$(cat <<'EOF' …)"` or a heredoc, and an editor):

```bash
git commit -m "feat(web): seat trend per team" -m "Harness-Node: N06-build-react"
```

Tell your QA agent to use the same trailer. When several build nodes share a branch, each is judged only
on the commits that name it; an untagged commit counts for every build node.

## What `harness plan complete` refuses

- a missing plan file, or an empty Files, Order, Risks or Proof section;
- a first code commit (outside `docs/specs/`) before the commit that filled the plan file;
- a changed file not under Files or Departures, or a listed file not changed and not under Departures.

## The critic's plan pass

In phases 5 and 6 the critic reads each build node's plan file against its diff: Files, Order and Proof
should describe what was actually built, every departure should have a reason that holds up (a missed
dependency, not scope creep), and Proof should name tests that exist and pass. A weak or missing reason
is a `critic-verdict` finding on that node.
