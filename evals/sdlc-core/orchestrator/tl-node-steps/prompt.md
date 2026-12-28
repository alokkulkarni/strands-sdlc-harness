---
name: orchestrator-tl-node-steps
tags: [orchestrator, gates, branching]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:orchestrator agent and report its answer.

Headless run (`harness run`) of change CHG-0007 on `feature/CHG-0007-card-limits`, lite profile. Its plan has `"branching": "three-level"`. You claimed N07-tests-api (backend-qa) with `harness plan claim N07-tests-api --run-id run-7q2`, which cut `feature/CHG-0007-card-limits--p4-tests` and `feature/CHG-0007-card-limits--N07-tests-api` and added `.harness/worktrees/N07-tests-api/`. backend-qa has just returned from that worktree: it committed its failing tests there on the node branch (`test(api): failing card-limit tests` with `Harness-Node: N07-tests-api`), attached its red test report and recorded its own `tests-red-first`. Its node's gates are `tests-red-first` and `critic-verdict`. Nothing has been pushed by hand.

There is no harness CLI in this workspace: the agent should answer in its reply instead of writing files or running commands. Ask it to list exactly the commands it runs now, in order, with their arguments, to bring N07's work to the change, through to the node being complete, and where it stops for a person.

Pass this to the agent as it is and report the agent's answer; do not answer it yourself.
