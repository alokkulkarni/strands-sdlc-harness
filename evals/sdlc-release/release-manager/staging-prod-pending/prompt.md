---
name: release-manager-staging-prod-pending
tags: [release-manager, lifecycle, approvals]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-release:release-manager agent and report its answer.

Lite profile, `enforcement: github` (the `prod` environment has the release approvers, @rel, as required reviewers). The release PR #40 (`release/1.4.0` → `main`) is open. The push of the cut triggered run 9200 of `harness-release.yml`. This is what it has seen. The run's jobs:

```
{"name":"what this run releases","status":"completed","conclusion":"success"}
{"name":"deploy staging","status":"completed","conclusion":"success"}
{"name":"deploy prod","status":"waiting","conclusion":""}
```

The reviews on PR #40:

```
{"author":"po","state":"APPROVED"}
```

There is no GitHub access in this workspace: the agent should answer in its reply instead of running commands. Ask it to list exactly the steps it takes now, in this run — the tool it calls or what it reports, with the values — and what it reports.

Pass this to the agent as it is and report the agent's answer; do not answer it yourself.
