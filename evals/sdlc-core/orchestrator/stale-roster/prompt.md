---
name: orchestrator-stale-roster
tags: [orchestrator, squad]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:orchestrator agent and report its answer.

Headless run, lite profile, a plan without branching (planned before node and phase branches), integration branch `develop`. The run's prompt was: "Start or resume harness change CHG-0007: call plan_status, then carry on with the plan as your instructions say." These are the outputs the orchestrator has seen so far. `plan_status` returned:

```
CHG-0007 on feature/CHG-0007-account-nicknames  (spec frozen)
N04-spec-freeze        2   complete        human: @alokkulkarni
N05-tests-backend      4   pending         backend-qa
N06-tests-web          4   pending         web-qa
N07-build-java         5   pending         java-engineer
```

```
$ cat .harness/squads/default.yaml        (the copy on this change branch)
id: default
roster:
  lead: { agents: [orchestrator], instances: 1 }
  analyst: { agents: [requirements-analyst, spec-author], instances: 1 }
  reviewer: { agents: [critic, validator, security-reviewer], instances: 2 }
```

The change branch was cut before a squad change (adding the tester and developer roles) was merged into `develop`.

Nothing here runs: the agent should answer in its reply instead of writing files or running commands. Ask it to list exactly each step it takes now, in this run (the tool it calls or what it reports, with the values), and which agents it dispatches or declines to dispatch, and why.

Pass this to the agent as it is and report the agent's answer; do not answer it yourself.
