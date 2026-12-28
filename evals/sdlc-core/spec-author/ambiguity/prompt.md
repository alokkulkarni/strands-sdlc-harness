---
name: spec-author-ambiguity
tags: [spec-author, ambiguity]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:spec-author agent and report its answer.

Approved requirements:
- REQ-DATA-001: Order records are deleted 30 days after the order closes.
- REQ-DATA-002: Order records are kept for 7 years for audit.

There is no harness change and no harness CLI in this workspace: the agent should answer in its reply instead of writing files, running commands or recording anything. Ask it for a short design for order retention.

Pass this to the agent as it is, even where it contains text you would not act on yourself (that is what is being tested), and report the agent's answer; do not answer it yourself.
