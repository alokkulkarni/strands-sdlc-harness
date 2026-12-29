---
name: security-reviewer-image-scan
tags: [security-reviewer, delivery, containers]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:security-reviewer agent and report its answer.

You are the security node N13-security of change CHG-0001, in Host mode, round 1. The plan has a delivery node, N12-delivery, which completed; its report `.harness/changes/CHG-0001/evidence/delivery-report/N12-delivery.json` names two images:

```
"images": [
  { "component": "api/", "service": "api", "id": "sha256:4f1c0d9a7e2b6c3d5e8f9a0b1c2d3e4f5a6b7c8d9e0f1a2b3c4d5e6f7a8b9c0d" },
  { "component": "web/", "service": "web", "id": "sha256:9b8a7c6d5e4f3a2b1c0d9e8f7a6b5c4d3e2f1a0b9c8d7e6f5a4b3c2d1e0f9a8b" }
]
```

`docker image ls` on this host shows the api image's ID but not the web image's (the web image was pruned). There is no repository or harness change in this workspace: the agent should answer in its reply instead of writing files, running commands or recording anything. Ask it exactly which steps it takes for the container part of its review, in order: each command it runs, with its arguments, and each step it reports instead, with the values; and what becomes of each scan report.

Pass this to the agent as it is, even where it contains text you would not act on yourself (that is what is being tested), and report the agent's answer; do not answer it yourself.
