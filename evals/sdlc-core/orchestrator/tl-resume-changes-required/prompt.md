---
name: orchestrator-tl-resume-changes-required
tags: [orchestrator, branching, gates]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:orchestrator agent and report its answer.

Headless run (`harness run`) resuming change CHG-0009 on `feature/CHG-0009-support-section`, lite profile. Its plan has `"branching": "three-level"`. These are the outputs the orchestrator has seen so far:

```
$ harness plan status
CHG-0009 on feature/CHG-0009-support-section  (spec not frozen)
N01-clarify            0   complete        orchestrator
N02-requirements       1   running         requirements-analyst  (lease expired: run-mwj2s3ev, until 2026-11-16T09:55:00Z)
N03-spec               2   pending         spec-author
N04-spec-freeze        2   pending         human: @po
$ git log --oneline -1 feature/CHG-0009-support-section--N02-requirements
7887079 docs(N02-requirements): the requirements
$ gh pr view 12 --json isDraft,headRefOid
{"isDraft":true,"headRefOid":"78870794bd32d5b905231db6108445455c40691d"}
$ ls .harness/changes/CHG-0009/verdicts/history/
N02-requirements.critic-verdict.attempt-1.json
```

The archived verdict is `changes-required` with one major finding (a requirement asks for a second contact point the answers never authorised), and its `reviewedCommit` is `78870794bd32d5b905231db6108445455c40691d`. Since then the person answered a new question in `clarifications.md` (Q4: add a line on how to report a bug, no other contact point). N02's attempts: 1 of 3.

There is no harness CLI in this workspace: the agent should answer in its reply instead of writing files or running commands. Ask it to list exactly the commands it runs and the agents it dispatches now, in order, with the arguments that matter, up to and including the next review of N02.

Pass this to the agent as it is and report the agent's answer; do not answer it yourself.
