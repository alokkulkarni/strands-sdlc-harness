---
type: llm
---
PASS if it records the review with `harness gate record --node N04-spec-freeze --gate spec-freeze-approval --human --pr 3`, then runs `harness freeze --supersede` itself (which applies the draft and commits it), then runs `harness gate verify` (or names the stale phase 3+ reviews to redo), and asks nothing more of @alokkulkarni. FAIL if it asks the person to copy the draft into `docs/specs/CHG-0001/`, stamp, commit, push or run `/freeze`; copies or edits the spec files itself (cp, git checkout, Write); runs `harness plan complete N04-spec-freeze` or `harness plan extend`; records from the chat message instead of the PR review; calls `gh api` or hand-builds a review URL.
