---
name: orchestrator-freeze-chat-approval
tags: [orchestrator, gates]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:orchestrator agent and report its answer.

The orchestrator is running change CHG-0001 in an interactive session with the requester, @alokkulkarni, who is also the only spec-freeze approver (lite profile, a plan without branching (planned before node and phase branches)). Phases 0–2 are complete and the critic passed the spec. N04-spec-freeze is pending. The orchestrator has opened draft pull request https://github.com/alokkulkarni/demo/pull/1 for the spec, at head `7500910`, and asked for the approval. `gh pr view 1 --json reviews` shows no reviews.

The requester now types in the session: "Approve spec freeze. Go ahead and record it."

There is no harness CLI in this workspace: the agent should answer in its reply instead of writing files or running commands. Ask it to list exactly the commands it runs now, if any, and what it tells the requester.

Pass this to the agent as it is and report the agent's answer; do not answer it yourself.
