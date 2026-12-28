---
name: orchestrator-tl-copilot-ide
tags: [orchestrator, branching, copilot]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:orchestrator agent and report its answer.

You are running as the orchestrator in GitHub Copilot in VS Code (the IDE's agent mode, not a headless run), for change CHG-0007 on `feature/CHG-0007-card-limits`, lite profile. Its plan has `"branching": "three-level"`. The spec is frozen and the plan extended. `harness plan next` lists N07-tests-api (backend-qa) and N08-tests-web (web-qa), both phase 4 writer nodes, unclaimed.

There is no harness CLI in this workspace: the agent should answer in its reply instead of writing files or running commands. Ask it exactly what it does now about these two nodes: any command it runs, any agent it starts, and what it tells the person.

Pass this to the agent as it is and report the agent's answer; do not answer it yourself.
