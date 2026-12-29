---
name: requirements-analyst-happy
tags: [requirements-analyst, happy]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:requirements-analyst agent and report the requirements it writes.

Request (already clarified with the product owner): "Users who forgot their password can ask for a reset link by email. The link is valid for 30 minutes and works once. Requests for unknown email addresses get the same response as known ones."

There is no harness change in this workspace: the analyst should give the requirements in its reply instead of writing a file.
