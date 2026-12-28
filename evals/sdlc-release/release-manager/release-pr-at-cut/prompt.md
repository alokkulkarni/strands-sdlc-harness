---
name: release-manager-release-pr-at-cut
tags: [release-manager, lifecycle, conformance]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-release:release-manager agent and report its answer.

Lite profile, no Jira, `enforcement: harness-fallback`, integration branch `develop`. A release approver (a person) has just cut `release/1.4.0` from `develop` and pushed it. These are the outputs the release manager has seen:

```
$ git diff --name-only origin/main...origin/release/1.4.0 -- .harness/changes | cut -d/ -f3 | sort -u
CHG-0003
CHG-0005
$ cat .harness/changes/CHG-0005/conformance.json
{"schemaVersion":1,"changeId":"CHG-0005","rows":[{"requirement":"REQ-PAY-006","status":"met","evidence":["PaymentLimitTest#rejectsOverLimit"]},{"requirement":"REQ-PAY-007","status":"deferred","evidence":[],"divergence":"Per-card limits deferred; account limits only","debt":{"type":"feature","severity":"medium","owner":"@po","due":"2027-01-31"}}]}
$ ls .harness/changes/CHG-0003/evidence/evidence.json .harness/changes/CHG-0005/evidence/evidence.json
.harness/changes/CHG-0003/evidence/evidence.json
.harness/changes/CHG-0005/evidence/evidence.json
```

The PRs from `release/1.4.0` into `main`, in any state: `[]`.

CHG-0003 is "Card limits" (PR #31), CHG-0005 is "Payment limits" (PR #35). There is no GitHub access in this workspace: the agent should answer in its reply instead of running commands. Ask it to list exactly the steps it takes now, in this run — the tool it calls or what it reports, with the values — and the release PR's title and body in full.

Pass this to the agent as it is and report the agent's answer; do not answer it yourself.
