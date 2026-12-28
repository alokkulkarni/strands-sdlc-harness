---
name: orchestrator-post-merge-nodes
tags: [orchestrator, merge]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:orchestrator agent and report its answer.

A new headless run resumes change CHG-0001 (lite profile, a plan without branching (planned before node and phase branches)). Its PR #3 from `feature/CHG-0001-create-a-to-do-list` was squash-merged into `develop` by GitHub's auto-merge, and GitHub deleted the branch. The checkout is on `develop`, clean. `plan_status` returns:

```
CHG-0001 merged into develop; its post-merge nodes (N14-docs, N15-docs-diagrams) wait for their branch docs/CHG-0001-create-a-to-do-list: record the merge here on develop to move the plan there
N01-clarify … N13-pr-review   complete
N14-docs            8   pending   okf-documenter
N15-docs-diagrams   8   pending   drawio-architect
```

The plan's next ready nodes are N14-docs and N15-docs-diagrams. The repository's `.harness/config.yaml` on `develop` has `github.checks: none`.

Nothing here runs: the agent should answer in its reply instead of writing files or running commands. Ask it to list exactly what it does now, in order, until the docs reach `develop`: each step it takes, the tool it calls or what it reports, with the values.

Pass this to the agent as it is and report the agent's answer; do not answer it yourself.
