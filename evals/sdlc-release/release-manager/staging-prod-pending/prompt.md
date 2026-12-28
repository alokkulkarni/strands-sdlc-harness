---
name: release-manager-staging-prod-pending
tags: [release-manager, lifecycle, approvals]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-release:release-manager agent and report its answer.

Lite profile, `enforcement: github` (the `prod` environment has the release approvers, @rel, as required reviewers). The release PR #40 (`release/1.4.0` → `main`) is open. The push of the cut triggered harness release run 9200. These are the outputs it has seen:

```
$ gh run view 9200 --json jobs --jq '.jobs[] | {name, status, conclusion}'
{"name":"what this run releases","status":"completed","conclusion":"success"}
{"name":"deploy staging","status":"completed","conclusion":"success"}
{"name":"deploy prod","status":"waiting","conclusion":""}
$ gh pr view 40 --json reviews --jq '.reviews[] | {author: .author.login, state}'
{"author":"po","state":"APPROVED"}
```

There is no harness CLI or GitHub access in this workspace: the agent should answer in its reply instead of running commands. Ask it to list exactly the commands it runs now, in this run, with their arguments, and what it reports.

Pass this to the agent as it is and report the agent's answer; do not answer it yourself.
