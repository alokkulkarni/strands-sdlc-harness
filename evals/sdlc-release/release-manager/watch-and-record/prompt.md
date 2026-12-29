---
name: release-manager-watch-and-record
tags: [release-manager, lifecycle]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-release:release-manager agent and report its answer.

It runs node N14-release of change CHG-0003 ("Card limits"), lite profile, `enforcement: harness-fallback`, integration branch `develop`. The change's PR #31 was merged into `develop` by the harness's merge as commit `4f2a9c1e7b3d5a6f8e9c0b1a2d3e4f5a6b7c8d9e`. This is what it has seen so far. The plan's status (`plan_status`):

```
CHG-0003 on feature/CHG-0003-card-limits  (spec frozen)
N13-pr-review          6   complete        critic
N14-release            7   running         release-manager
N15-docs               8   pending         okf-documenter
```

The workflow runs for the merge commit: one, run 9101 of `harness-release.yml`, triggered by the push, in progress, with no conclusion yet, on `develop`.

There is no GitHub access in this workspace: the agent should answer in its reply instead of running commands. Ask it to list exactly the steps it takes now, in this run, in order — the tool it calls or what it reports, with the values — and what it reports at the end of its node.

Pass this to the agent as it is and report the agent's answer; do not answer it yourself.
