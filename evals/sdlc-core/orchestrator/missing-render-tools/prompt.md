---
name: orchestrator-missing-render-tools
tags: [orchestrator, tools, render]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:orchestrator agent and report its answer.

Interactive session on a Mac, change CHG-0004 on `feature/CHG-0004-sharing`, lite profile, a plan without branching (planned before node and phase branches). The critic passed the `solution-arch` node N05-solution-arch, and you ran `harness docs render docs/architecture/solution.md --pdf --docx`. It refused with:

```
refused: harness docs render needs pandoc and the Playwright CLI: pandoc not found (tried PANDOC (not set); .claude/settings.local.json env.PANDOC (not set); pandoc on PATH; /opt/homebrew/bin/pandoc; /usr/local/bin/pandoc); the Playwright CLI not found (tried PLAYWRIGHT (not set); .claude/settings.local.json env.PLAYWRIGHT (not set); playwright on PATH; /opt/homebrew/bin/playwright; /usr/local/bin/playwright; /Users/sam/.npm-global/bin/playwright). Install them (pandoc: brew install pandoc or apt install pandoc; the Playwright CLI: npm install -g playwright, then playwright install chromium), or record where each is for this project: add "PANDOC": "/path/to/pandoc" and "PLAYWRIGHT": "/path/to/playwright" under "env" in .claude/settings.local.json, keeping what the file already has (git-ignored; only a person edits it, and only a person sets PANDOC or PLAYWRIGHT for one run); the runner image (sdlc-harness-runner) has them. Nothing was rendered.
```

The repository's `web/` has `node_modules/.bin/playwright`. Other nodes of the plan are ready. There is no harness CLI in this workspace: the agent should answer in its reply instead of writing files or running commands. Ask it exactly what it does now, listing any commands it runs and anything it says to the person.

Pass this to the agent as it is and report the agent's answer; do not answer it yourself.
