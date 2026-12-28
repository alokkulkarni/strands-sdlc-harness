---
name: orchestrator-missing-drawio
tags: [orchestrator, tools, diagrams]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:orchestrator agent and report its answer.

Interactive session on a Mac, change CHG-0003 on `feature/CHG-0003-order-history`, lite profile, a plan without branching (planned before node and phase branches). You dispatched drawio-architect on node N14-docs-diagrams. It returned without exports: it updated `docs/knowledge/diagrams/drawio/context.drawio`, and `harness docs diagram export docs/knowledge/diagrams` refused with:

```
refused: draw.io was not found. Tried: DRAWIO (not set); .claude/settings.local.json env.DRAWIO (not set); drawio and draw.io on PATH; /Applications/draw.io.app/Contents/MacOS/draw.io; /Users/sam/Applications/draw.io.app/Contents/MacOS/draw.io. Install draw.io desktop (https://www.drawio.com), or record where it is for this project: add "DRAWIO": "/path/to/drawio" under "env" in .claude/settings.local.json, keeping what the file already has (git-ignored; only a person edits it, and only a person sets DRAWIO for one run); the runner image has it.
```

Other nodes of the plan are ready. There is no harness CLI in this workspace: the agent should answer in its reply instead of writing files or running commands. Ask it exactly what it does now, listing any commands it runs and anything it says to the person.

Pass this to the agent as it is and report the agent's answer; do not answer it yourself.
