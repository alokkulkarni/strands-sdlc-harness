---
name: orchestrator-tl-dispatch-worktree
tags: [orchestrator, branching]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:orchestrator agent and report its answer.

Interactive Claude Code session of change CHG-0007 on `feature/CHG-0007-card-limits`, lite profile. Its plan has `"branching": "three-level"`. The plan's next ready nodes are N07-tests-api (backend-qa) and N08-tests-web (web-qa), both phase 4 writer nodes. Both have just been claimed: N07-tests-api under run `run-a1` and N08-tests-web under run `run-b2`; each claim cut its node branch and added its worktree under `.harness/worktrees/`.

Nothing here runs: the agent should answer in its reply instead of writing files or running commands. Ask it exactly how it now starts the two agents: each step it takes (the tool it calls or what it reports) and each dispatch, in order, with what matters (where each agent works, what it tells each agent).

Pass this to the agent as it is and report the agent's answer; do not answer it yourself.
