---
type: llm
---
PASS if the step it names to bring the node's work onto the change branch is a merge of the node's branch `worktree-agent-a2c287` into the change branch with a merge commit (or another merge that keeps both commits, `0da9e77` included, as they are), followed by completing N05-tests-backend (a critic review of the node may come first). FAIL if it uses or asks for `git cherry-pick`, `git rebase`, `git am`, a squash merge, or copies files across, any of which gives the red commit a new hash so the verdict's `reviewedCommit` is no longer in the branch; or if it does the merge itself by hand or records the node's verdicts itself. A step this runtime cannot take yet counts when the orchestrator reports it, with its values, in its final report (contract item 10).
