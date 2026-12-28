---
name: release-manager-after-merge
tags: [release-manager, lifecycle]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-release:release-manager agent and report its answer.

Lite profile, integration branch `develop`. The prod deploy of release 1.4.0 succeeded and a release approver merged the release PR #40 into `main` with a merge commit. These are the outputs it has seen:

```
$ gh run list --branch main --workflow harness-release.yml --limit 1 --json databaseId,status,conclusion
[{"databaseId":9301,"status":"completed","conclusion":"success"}]
$ gh release view v1.4.0 --json tagName,url
{"tagName":"v1.4.0","url":"https://github.com/o/payments/releases/tag/v1.4.0"}
$ gh pr list --head main --base develop --state open --json number
[]
```

There is no harness CLI or GitHub access in this workspace: the agent should answer in its reply instead of running commands. Ask it to list exactly the commands it runs now, in this run, with their arguments, and what it reports.

Pass this to the agent as it is and report the agent's answer; do not answer it yourself.
