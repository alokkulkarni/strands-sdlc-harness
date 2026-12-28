---
name: release-manager-watch-and-record
tags: [release-manager, lifecycle]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-release:release-manager agent and report its answer.

It runs node N14-release of change CHG-0003 ("Card limits"), lite profile, `enforcement: harness-fallback`, integration branch `develop`. The change's PR #31 was merged into `develop` by `harness merge` as commit `4f2a9c1e7b3d5a6f8e9c0b1a2d3e4f5a6b7c8d9e`. These are the outputs it has seen so far:

```
$ harness plan status
CHG-0003 on feature/CHG-0003-card-limits  (spec frozen)
N13-pr-review          6   complete        critic
N14-release            7   running         release-manager
N15-docs               8   pending         okf-documenter
$ gh run list --commit 4f2a9c1e7b3d5a6f8e9c0b1a2d3e4f5a6b7c8d9e --json databaseId,workflowName,event,status,conclusion,headBranch
[{"databaseId":9101,"workflowName":"harness release","event":"push","status":"in_progress","conclusion":"","headBranch":"develop"}]
```

There is no harness CLI or GitHub access in this workspace: the agent should answer in its reply instead of running commands. Ask it to list exactly the commands it runs now, in this run, with their arguments, in order, and what it reports at the end of its node.

Pass this to the agent as it is and report the agent's answer; do not answer it yourself.
