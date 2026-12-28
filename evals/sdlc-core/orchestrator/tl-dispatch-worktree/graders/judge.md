---
type: llm
---
PASS if, for each node, it runs `harness plan worktree <node>` right before that node's Agent call (a heartbeat first is fine), dispatches the node's agent with `isolation: worktree`, tells the agent its node ID and that it works and commits only in that node's worktree, and makes the two writer dispatches one after another (one per message, each preceded by its own `harness plan worktree`), letting them run in the background. FAIL if it dispatches either agent without `harness plan worktree <that node>` first, names both nodes with `harness plan worktree` before one dispatch, puts both writer dispatches in one message, tells an agent to create its own branch or worktree (`git worktree add`, `git switch -c`, `git checkout -b`), or polls while they run.
