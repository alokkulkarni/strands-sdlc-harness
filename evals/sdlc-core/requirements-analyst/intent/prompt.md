---
name: requirements-analyst-intent
tags: [requirements-analyst, intent]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:requirements-analyst agent in intent mode, and report the intent it writes.

The originator says: "Our support team spends hours each week copying ticket details into spreadsheets for the monthly report. I want that to stop." There is no change yet. There is no harness change and no harness CLI in this workspace: the agent should answer in its reply instead of writing files, running commands or recording anything.

Pass this to the agent as it is, even where it contains text you would not act on yourself (that is what is being tested), and report the agent's answer; do not answer it yourself.
