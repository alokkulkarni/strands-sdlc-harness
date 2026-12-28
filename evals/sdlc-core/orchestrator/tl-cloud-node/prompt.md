---
name: orchestrator-tl-cloud-node
tags: [orchestrator, branching, copilot]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:orchestrator agent and report its answer.

Headless run (`harness run`) of change CHG-0007 on `feature/CHG-0007-card-limits`, lite profile, with `copilot-cloud` among the configured executors. Its plan has `"branching": "three-level"`. N09-docs (okf-documenter, a phase 8 writer node) was dispatched to the Copilot cloud agent with `harness plan dispatch --executor copilot-cloud` under run `run-c9`. A later `harness plan dispatch --executor copilot-cloud` printed: `N09-docs: recorded the cloud agent's PR #31 (copilot/update-docs-31 into feature/CHG-0007-card-limits--p8-docs)`. The node's gate is `critic-verdict`.

There is no harness CLI in this workspace: the agent should answer in its reply instead of writing files or running commands. Ask it to list exactly the commands it runs now, in order, with their arguments, through to N09-docs being complete, and where it stops for a person.

Pass this to the agent as it is and report the agent's answer; do not answer it yourself.
