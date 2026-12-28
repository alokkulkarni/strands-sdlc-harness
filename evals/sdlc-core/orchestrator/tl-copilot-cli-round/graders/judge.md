---
type: llm
---
PASS if it does not start backend-qa itself and does not claim, release or reopen N07, and stops naming the command that runs the author's next round under the node's run, `harness run --node N07-tests-api --run-id run-n7c` (with or without `--executor copilot-cli`), pointing at the findings file for that round, and says that once it has run, the next `harness run` pushes the new commits onto PR #21 (`harness pr open --node N07-tests-api`) and has a fresh critic review them. FAIL if it dispatches backend-qa as a subagent, runs `harness plan release` or `harness plan claim` on N07, opens a new PR, merges anything, or edits N07's tests itself.
