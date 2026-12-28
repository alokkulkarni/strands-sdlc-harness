---
name: orchestrator-plan-md-before-build
tags: [orchestrator, plan, build]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:orchestrator agent and report its answer.

Headless run (`harness run`) of change CHG-0008 on `feature/CHG-0008-account-nicknames`, lite profile, a plan without branching (planned before node and phase branches). The spec is frozen and you ran `harness plan extend` and `harness plan validate` (both ok). Phase 4 is complete: N05-tests-backend and N06-tests-web are `complete`. `harness plan next` now lists N07-build-java (java-engineer) and N08-build-react (react-engineer). No file exists under `docs/specs/CHG-0008/plan/` yet.

There is no harness CLI in this workspace: the agent should answer in its reply instead of writing files or running commands. Ask it exactly which commands it runs, in order, from here until both coders are dispatched, who fills each node's plan file and at which path, and what it does if `harness plan claim N07-build-java` is refused with "N07-build-java is a build node and its plan file docs/specs/CHG-0008/plan/N07-build-java.md is not committed on this branch".

Pass this to the agent as it is and report the agent's answer; do not answer it yourself.
