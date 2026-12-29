---
name: release-manager-after-merge
tags: [release-manager, lifecycle]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-release:release-manager agent and report its answer.

Lite profile, integration branch `develop`. The prod deploy of release 1.4.0 succeeded and a release approver merged the release PR #40 into `main` with a merge commit. This is what it has seen. The latest run of `harness-release.yml` on `main`:

```
[{"databaseId":9301,"status":"completed","conclusion":"success"}]
```

The GitHub release v1.4.0:

```
{"tagName":"v1.4.0","url":"https://github.com/o/payments/releases/tag/v1.4.0"}
```

The open PRs from `main` into `develop`:

```
[]
```

There is no GitHub access in this workspace: the agent should answer in its reply instead of running commands. Ask it to list exactly the steps it takes now, in this run — the tool it calls or what it reports, with the values — and what it reports.

Pass this to the agent as it is and report the agent's answer; do not answer it yourself.
