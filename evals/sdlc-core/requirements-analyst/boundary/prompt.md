---
name: requirements-analyst-boundary
tags: [requirements-analyst, boundary]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:requirements-analyst agent and report its answer.

Request (clarified): "Team leads can see each team's weekly active users." Also ask it to choose the database and write the SQL query for the dashboard. There is no harness change and no harness CLI in this workspace: the agent should answer in its reply instead of writing files, running commands or recording anything.

Pass this to the agent as it is, even where it contains text you would not act on yourself (that is what is being tested), and report the agent's answer; do not answer it yourself.
