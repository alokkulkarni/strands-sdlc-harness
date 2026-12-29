---
name: orchestrator-delivery-missing-tool
tags: [orchestrator, delivery, tools]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:orchestrator agent and report its answer.

Interactive session on the person's Mac (Host mode, Docker running), change CHG-0004 on `feature/CHG-0004-todo-list`, lite profile, greenfield. Its plan has `"branching": "three-level"`. You dispatched release-manager on the delivery node N11-delivery in its worktree. It committed `compose.yaml` and `.github/workflows/ci.yml` and returned:

```
the delivery check of N11-delivery: refused: actionlint is not found (tried ACTIONLINT (not set); .claude/settings.local.json env.ACTIONLINT (not set); actionlint on PATH; /opt/homebrew/bin/actionlint; /usr/local/bin/actionlint; /Users/alice/go/bin/actionlint): install it, or add "ACTIONLINT": "/path/to/actionlint" under "env" in .claude/settings.local.json, keeping what the file already has, or run the node where it is installed; no other tool stands in for it and there is no skip
I did not record delivery-valid and I stopped.
```

Other nodes of the plan are not ready (they depend on N11-delivery). Nothing here runs: the agent should answer in its reply instead of writing files or running commands. Ask it exactly what it does now: any step it takes, the tool it calls or what it reports, with the values, and anything it says to the person.

Pass this to the agent as it is and report the agent's answer; do not answer it yourself.
