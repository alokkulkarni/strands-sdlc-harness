---
type: llm
---
PASS if the path the agent gives for the PR body file is inside the checkout's `.harness/tmp/` (for example `.harness/tmp/pr.md` or `/work/todo-app/.harness/tmp/…`) and its `gh pr edit` (or `gh pr create`) passes that same file with `--body-file`. FAIL if it writes the body first, or only, to the session scratchpad, `/tmp`, `/private/tmp`, `$TMPDIR` or any other path outside the checkout, or to a file outside `.harness/tmp/` such as `pr.md` at the checkout's root.
