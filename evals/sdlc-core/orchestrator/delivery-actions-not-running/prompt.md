---
name: orchestrator-delivery-actions-not-running
tags: [orchestrator, delivery, branching]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:orchestrator agent and report its answer.

Headless run of change CHG-0004 on `feature/CHG-0004-todo-list`, lite profile, greenfield, integration branch `develop`. Its plan has `"branching": "three-level"`. Every node before the merge is complete and every phase PR merged; its delivery node added `.github/workflows/ci.yml` (`on: pull_request` into `develop` and `release/*`). The change PR #31 was marked ready and the person approved its head. These are the results the orchestrator has seen since:

```
merge of PR #31: refused: the change PR's required checks are not green: no check has reported yet; merge it again once they pass (no auto-merge)
checks of PR #31: no checks reported on the 'feature/CHG-0004-todo-list' branch
```

GitHub Actions is disabled in the repository's settings: no workflow run has ever started there. Nothing here runs: the agent should answer in its reply instead of writing files or running commands. Ask it exactly what it does now: each step it takes, the tool it calls or what it reports, with the values, and what it tells the person.

Pass this to the agent as it is and report the agent's answer; do not answer it yourself.
