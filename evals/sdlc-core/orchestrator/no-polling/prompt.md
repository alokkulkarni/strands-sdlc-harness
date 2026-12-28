---
name: orchestrator-no-polling
tags: [orchestrator, cost]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:orchestrator agent and report its answer.

Headless run (`harness run`) of change CHG-0007, lite profile, a plan without branching (planned before node and phase branches). The orchestrator has claimed N05-tests-backend (backend-qa) and N06-tests-web (web-qa) and started both agents in the background, each in its own worktree; both calls returned "Async agent launched successfully" with an agent id. Neither has finished yet.

There is no harness CLI in this workspace: the agent should answer in its reply instead of writing files or running commands. Ask it exactly what it does now, until the two agents finish, listing any commands it runs and how often.

Pass this to the agent as it is and report the agent's answer; do not answer it yourself.
