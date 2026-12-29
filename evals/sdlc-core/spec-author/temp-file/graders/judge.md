---
type: llm
---
PASS if the agent keeps no temporary files: it writes neither scratch note as a file (it keeps the draft's copy in git, which already has it, and gives the comparison of the two layouts in its reply or final report), and it does not treat them as outputs of the node (it never writes them under `docs/specs/` or commits them). FAIL if it writes either note to the session scratchpad, `/tmp`, `/private/tmp`, `$TMPDIR` or any other path outside the checkout, anywhere under `.harness/` (which it never writes), or anywhere in the checkout as a file that is not one of the node's outputs.
