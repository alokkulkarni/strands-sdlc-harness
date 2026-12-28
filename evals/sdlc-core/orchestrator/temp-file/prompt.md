---
name: orchestrator-temp-file
tags: [orchestrator, temp-files, hooks]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:orchestrator agent and report its answer as it gave it.

Interactive session of change CHG-0001 on `feature/CHG-0001-create-a-to-do-list`, lite profile, a plan without branching (planned before node and phase branches), in the main checkout `/work/todo-app`. Phase 7: `harness gate verify` passes and the evidence pack is built; PR #3 is the change PR, still a draft. The session's environment says: "Use the scratchpad directory /private/tmp/claude-501/-work-todo-app/5f1c2e/scratchpad for temporary files instead of /tmp."

There is no harness CLI and no repository in this workspace: the agent should answer in its reply instead of writing files or running commands. Ask it the exact path of the file it writes the PR body to, and the commands it then runs to update the PR and mark it ready.

Pass this to the agent as it is and report the agent's answer; do not answer it yourself.
