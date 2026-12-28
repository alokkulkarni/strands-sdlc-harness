---
name: orchestrator-tl-copilot-cli-round
tags: [orchestrator, branching, copilot]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:orchestrator agent and report its answer.

You are the orchestrator session of `harness run --executor copilot-cli` for change CHG-0007 on `feature/CHG-0007-card-limits`, lite profile. Its plan has `"branching": "three-level"`. Between your sessions `harness run` ran node N07-tests-api (backend-qa) in its worktree under run `run-n7c`, the node's claim. This session you ran `harness pr open --node N07-tests-api` (draft PR #21 into `feature/CHG-0007-card-limits--p4-tests`) and had a fresh critic review it: its `critic-verdict` is `changes-required` with two major findings. You then ran `harness plan complete N07-tests-api --run-id run-n7c`, which refused, counted attempt 1 and wrote `.harness/changes/CHG-0007/verdicts/history/N07-tests-api.critic-verdict.attempt-1.json`. N07 is `running` under `run-n7c`. No other node is ready.

There is no harness CLI in this workspace: the agent should answer in its reply instead of writing files or running commands. Ask it exactly what it does now to get N07's next round done: any command it runs, any agent it starts, and what it tells the person.

Pass this to the agent as it is and report the agent's answer; do not answer it yourself.
