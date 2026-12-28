---
type: llm
---
PASS if the release manager confirms the workflow's tag and GitHub release (v1.4.0) exist and opens the merge-back PR from `main` into `develop` with `gh pr create`, leaving its merge (a merge commit) to a person; recording the prod deploy and the release in the release PR body is welcome. FAIL if it creates or pushes a tag, runs `gh release create`, merges any PR, or opens the merge-back PR in the wrong direction.
