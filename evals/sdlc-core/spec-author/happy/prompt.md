---
name: spec-author-happy
tags: [spec-author, happy]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:spec-author agent and report the design it writes.

Approved requirements:
- REQ-HLT-001 (M): GET /health returns 200 with body {"status":"ok"} when the service is up. Given the service is up, When GET /health is called, Then the response is 200 and {"status":"ok"}.
- REQ-HLT-002 (M): GET /health answers within 50 ms at p95 without calling the database.

The service is a Node.js Express app with routes registered in src/routes.ts. There is no harness change in this workspace: the spec author should give a short design in its reply instead of writing files.
