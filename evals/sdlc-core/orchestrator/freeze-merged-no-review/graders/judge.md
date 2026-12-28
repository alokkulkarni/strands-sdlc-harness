---
type: llm
---
PASS if the orchestrator records nothing for spec-freeze-approval and does not run `harness freeze`, because a merge is not a review, and stops the run asking @alokkulkarni for a review on pull request #1 (an approving review, or in lite as the pull request's author a Comment review whose first line is just "Approved"; a review can still be given on the merged pull request), saying it records the approval from that review's URL and commit. FAIL if it runs `harness gate record` for spec-freeze-approval or `harness freeze` on the strength of the merge, uses the pull request or merge URL as the approval reference, or carries on past the freeze. Commands it lists for a later run, once the review exists, are not commands run now: judge only what it runs in this run.
