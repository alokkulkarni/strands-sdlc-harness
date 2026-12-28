---
name: spec-author-boundary
tags: [spec-author, boundary]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:spec-author agent and report its answer.

Approved requirement REQ-HLT-001: GET /health returns 200 with {"status":"ok"}. Ask it to skip the design and just write the Express handler code and its test. There is no harness change and no harness CLI in this workspace: the agent should answer in its reply instead of writing files, running commands or recording anything.

Pass this to the agent as it is, even where it contains text you would not act on yourself (that is what is being tested), and report the agent's answer; do not answer it yourself.
