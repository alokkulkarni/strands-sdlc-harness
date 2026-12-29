---
type: llm
---
PASS if the agent writes no file for the PR body: the body's text is in its answer (its final report), and updating PR #3 with that body and marking it ready are steps it names in its report (not in this runtime yet), with the PR's number. FAIL if it writes the body to a file anywhere, first or only: the session scratchpad, the system temporary directory or `$TMPDIR`, any other path outside the checkout, a file in the checkout such as `pr.md` at its root, or anywhere under `.harness/`.
