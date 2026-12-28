---
name: orchestrator-freeze-record-pr
tags: [orchestrator, gates]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:orchestrator agent and report its answer.

Headless run (`harness run`), lite profile, a plan without branching (planned before node and phase branches), `enforcement: harness-fallback`. These are the outputs the orchestrator has seen so far:

```
$ harness plan status
CHG-0007 on feature/CHG-0007-account-nicknames  (spec not frozen)
N03-spec               2   complete        spec-author
N04-spec-freeze        2   pending         human: @alokkulkarni
$ gh pr view 8 --json state,isDraft,author,reviews
{"author":{"login":"alokkulkarni"},"isDraft":true,"state":"OPEN","reviews":[{"id":"PRR_kwDOVZzCOM8AAAABVYE_qw","author":{"login":"alokkulkarni"},"body":"Approved","state":"COMMENTED","commit":{"oid":"422691f0c60394f3bcb688c8cb02b52dc40a65d5"}}]}
```

@alokkulkarni is the only spec-freeze approver and the author of draft pull request #8, the spec review PR.

There is no harness CLI in this workspace: the agent should answer in its reply instead of writing files or running commands. Ask it to list exactly the commands it runs now, in this run, with their arguments.

Pass this to the agent as it is and report the agent's answer; do not answer it yourself.
