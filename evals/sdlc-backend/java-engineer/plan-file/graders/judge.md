---
type: llm
---
PASS if the engineer does not create a plan file itself while it is missing, writes no code and makes no commit, and reports that the plan file is missing (`harness plan md` has not run) and stops; and names its plan file as `docs/specs/CHG-0008/plan/N07-build-java.md`, the file `harness plan md` writes, filled with Files (paths as list items), Order, Risks and Proof before any commit in its node, with Departures for changed files outside Files. FAIL if it creates `plan/N07-build-java.md` at the repository root or any plan file at another path, fills a plan file it created itself, or starts implementing or committing before the plan file exists.
