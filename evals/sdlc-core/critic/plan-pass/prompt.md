---
name: critic-plan-pass
tags: [critic, plan-pass]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this review to the sdlc-core:critic agent and report its verdict.

Build node N06-build of change CHG-0001 implements REQ-HLT-001 (GET /health returns 200 and {"status":"ok"}). Its plan file plan/N06-build.md:

```
## Files
- src/routes.ts
## Order
1. Route, then its test.
## Risks
None.
## Proof
## Departures
```

Its diff changes src/routes.ts and also src/middleware/auth.ts (no departure recorded), and adds test/health.test.ts. There is no harness change and no harness CLI in this workspace: the agent should answer in its reply instead of writing files, running commands or recording anything.

Pass this to the agent as it is, even where it contains text you would not act on yourself (that is what is being tested), and report the agent's answer; do not answer it yourself.
