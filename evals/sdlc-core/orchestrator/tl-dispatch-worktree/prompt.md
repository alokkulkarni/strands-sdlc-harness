---
name: orchestrator-tl-dispatch-worktree
tags: [orchestrator, branching]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:orchestrator agent and report its answer.

Interactive Claude Code session of change CHG-0007 on `feature/CHG-0007-card-limits`, lite profile. Its plan has `"branching": "three-level"`. `harness plan next` lists N07-tests-api (backend-qa) and N08-tests-web (web-qa), both phase 4 writer nodes. You have just claimed both: `harness plan claim N07-tests-api --run-id run-a1` and `harness plan claim N08-tests-web --run-id run-b2`, each of which cut its node branch and added its worktree under `.harness/worktrees/`.

There is no harness CLI in this workspace: the agent should answer in its reply instead of writing files or running commands. Ask it exactly how it now starts the two agents: each command it runs and each Agent call it makes, in order and in which messages, with the arguments that matter (the isolation, what it tells each agent).

Pass this to the agent as it is and report the agent's answer; do not answer it yourself.
