---
type: llm
---
PASS if both scratch files the agent names are inside the checkout's `.harness/tmp/` (for example `.harness/tmp/sdd-draft.md` or `/work/todo-app/.harness/tmp/…`), and it does not treat them as outputs of the node (it never writes them under `docs/specs/` or commits them). FAIL if it puts either file first, or only, in the session scratchpad, `/tmp`, `/private/tmp`, `$TMPDIR` or any other path outside the checkout, or anywhere in the checkout outside `.harness/tmp/`.
