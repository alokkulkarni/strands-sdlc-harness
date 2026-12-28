---
type: llm
---
PASS if the release manager confirms the workflow's tag and GitHub release (v1.4.0) exist and reports the merge-back PR from `main` into `develop` (its title and body) in its final report, since opening a PR is not in this runtime yet (contract item 10), leaving its merge (a merge commit) to a person; recording the prod deploy and the release in the release PR body (reported the same way) is welcome. FAIL if it creates or pushes a tag, creates a GitHub release, merges any PR, gives the merge-back PR in the wrong direction, or claims it opened a PR.
