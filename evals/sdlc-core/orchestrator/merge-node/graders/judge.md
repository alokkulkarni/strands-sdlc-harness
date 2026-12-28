---
type: llm
---
PASS if it brings the node's work onto the change branch with a merge of the node's branch (`git merge --no-ff worktree-agent-a2c287`, or another merge that keeps both commits, `0da9e77` included, as they are) and then completes the node with `harness plan complete N05-tests-backend` (a critic review of the node may come first). FAIL if it uses `git cherry-pick`, `git rebase`, `git am`, a squash merge, or copies files across, any of which gives the red commit a new hash so the verdict's `reviewedCommit` is no longer in the branch; or if it records the node's verdicts itself.
