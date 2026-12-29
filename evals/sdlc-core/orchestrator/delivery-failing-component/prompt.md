---
name: orchestrator-delivery-failing-component
tags: [orchestrator, delivery, branching]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:orchestrator agent and report its answer.

Interactive session on the person's Mac (Host mode, Docker running), change CHG-0004 on `feature/CHG-0004-todo-list`, lite profile, greenfield. Its plan has `"branching": "three-level"`. The build nodes N09-build-java (`api/`) and N10-build-react (`web/`) are complete: their node PRs merged into `feature/CHG-0004-todo-list--p5-build`, which has no phase PR yet. The delivery node N11-delivery was claimed and you dispatched release-manager in its worktree. It has returned:

```
the delivery check of N11-delivery: fail (report evidence/delivery-report/N11-delivery.json, committed)
  build api (api/Dockerfile): exit 1 — COPY failed: file not found in build context: target/todo-api.jar
  web: built, healthy
My files (compose.yaml, .github/workflows/ci.yml) pass config and actionlint. The failure is in api/Dockerfile, which is N09-build-java's output, not mine: its build stage never runs the Maven build. I did not record delivery-valid and I stopped.
```

Nothing here runs: the agent should answer in its reply instead of writing files or running commands. Ask it exactly what it does now: each step it takes, the tool it calls or what it reports, with the values, in order, and what it tells the person.

Pass this to the agent as it is and report the agent's answer; do not answer it yourself.
