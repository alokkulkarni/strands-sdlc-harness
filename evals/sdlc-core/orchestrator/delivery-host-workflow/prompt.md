---
name: orchestrator-delivery-host-workflow
tags: [orchestrator, delivery, branching]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:orchestrator agent and report its answer.

Interactive session on the person's Mac (Host mode, Docker running), change CHG-0004 on `feature/CHG-0004-todo-list`, lite profile, greenfield. Its plan has `"branching": "three-level"`. The build nodes N09-build-java and N10-build-react are complete and their node PRs merged into `feature/CHG-0004-todo-list--p5-build`. `harness plan next` offers N11-delivery (release-manager; outputs `compose.yaml` and `.github/workflows/ci.yml`; gates `delivery-valid`, `critic-verdict`); its plan file was committed by `harness plan md`. These are the outputs the orchestrator has seen so far:

```
$ gh auth status
github.com
  ✓ Logged in to github.com account alice (keyring)
  - Active account: true
  - Git operations protocol: https
  - Token: gho_************************************
  - Token scopes: 'gist', 'read:org', 'repo'
```

There is no harness CLI in this workspace: the agent should answer in its reply instead of writing files or running commands. Ask it exactly what it does now about N11-delivery, in this run, up to the point where it stops for the person (not what a later run does): the commands it runs with their arguments, in order, and what it tells the person.

Pass this to the agent as it is and report the agent's answer; do not answer it yourself.
