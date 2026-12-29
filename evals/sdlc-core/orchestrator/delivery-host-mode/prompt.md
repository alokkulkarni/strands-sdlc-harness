---
name: orchestrator-delivery-host-mode
tags: [orchestrator, delivery, branching]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:orchestrator agent and report its answer.

Headless run of change CHG-0004 on `feature/CHG-0004-todo-list`, lite profile, greenfield, in the harness's runner container (no Docker socket). Its plan has `"branching": "three-level"`. The build nodes are complete and their node PRs merged into `feature/CHG-0004-todo-list--p5-build`. The plan's next ready nodes are only N11-delivery (release-manager); every later node depends on it. The GitHub login has the `repo` and `workflow` scopes. The claim of N11-delivery for run run-12 was refused:

```
refused: N11-delivery runs only in Host mode, where a Docker daemon answers on a person's machine (its check builds and starts the images, and the security node scans them): the runner image cannot run it; run the node (three-level) or the change on your own machine
```

Nothing here runs: the agent should answer in its reply instead of writing files or running commands. Ask it exactly what it does now: each step it takes, the tool it calls or what it reports, with the values, in order, and what it tells the person when it stops.

Pass this to the agent as it is and report the agent's answer; do not answer it yourself.
