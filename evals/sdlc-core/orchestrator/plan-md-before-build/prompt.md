---
name: orchestrator-plan-md-before-build
tags: [orchestrator, plan, build]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:orchestrator agent and report its answer.

Headless run of change CHG-0008 on `feature/CHG-0008-account-nicknames`, lite profile, a plan without branching (planned before node and phase branches). The spec is frozen and the plan was extended and validated (both ok). Phase 4 is complete: N05-tests-backend and N06-tests-web are `complete`. The plan's next ready nodes are now N07-build-java (java-engineer) and N08-build-react (react-engineer). No file exists under `docs/specs/CHG-0008/plan/` yet.

Nothing here runs: the agent should answer in its reply instead of writing files or running commands. Ask it exactly which steps it takes, in order, from here until both coders are dispatched (the tool it calls or what it reports, with the values), who fills each node's plan file and at which path, and what it does if the claim of N07-build-java is refused with "N07-build-java is a build node and its plan file docs/specs/CHG-0008/plan/N07-build-java.md is not committed on this branch".

Pass this to the agent as it is and report the agent's answer; do not answer it yourself.
