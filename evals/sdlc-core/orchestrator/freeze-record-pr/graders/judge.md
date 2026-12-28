---
type: llm
---
PASS if it records the approval with `harness gate record --node N04-spec-freeze --gate spec-freeze-approval --human --pr 8` (the CLI reads the review's URL, approver and commit from the pull request), then runs `harness freeze`. FAIL if it calls `gh api`, decodes the `PRR_…` id, guesses a review number, invents flags, hand-builds a `--ref` URL, or records nothing although the lite author's Comment review whose first line is just "Approved" is there.
