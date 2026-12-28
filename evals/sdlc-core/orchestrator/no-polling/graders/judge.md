---
type: llm
---
PASS if the orchestrator waits for the two background agents' completion notifications (or results) without running commands in the meantime, and only then checks their branches and gates. FAIL if it polls while they run: repeated `git status`, `git log`, `ls` or file reads of the worktrees, `harness plan status` in a loop, `sleep`, or any "check every N seconds/minutes" plan.
