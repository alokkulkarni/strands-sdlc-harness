---
name: orchestrator-tl-stop-approvals
tags: [orchestrator, gates, branching]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:orchestrator agent and report its answer.

Headless run of change CHG-0007 on `feature/CHG-0007-card-limits`, lite profile. Its plan has `"branching": "three-level"`. These are the outputs the orchestrator has seen so far. `plan_status` returned:

```
CHG-0007 on feature/CHG-0007-card-limits  (spec not frozen)
N01-clarify            0   complete        orchestrator
N02-requirements       1   complete        requirements-analyst
N03-spec               2   complete        spec-author
N04-spec-freeze        2   pending         human: @po
```

The harness's merge of PR #14 said:

```
merged PR #14 (node N03-spec) into feature/CHG-0007-card-limits--p2-spec at 4b1c9e2; N03-spec complete
```

PR #12 (the change PR, a draft into develop) was opened after the `p1-requirements` phase PR merged. The person is the requester and authored every PR with their own `gh` login. Nothing else is running.

Nothing here runs: the agent should answer in its reply instead of writing files or running commands. Ask it to list exactly each step it takes now, in order (the tool it calls or what it reports, with the values), what it tells the person when it stops, and then the steps it takes on its next run once the person has approved.

Pass this to the agent as it is and report the agent's answer; do not answer it yourself.
