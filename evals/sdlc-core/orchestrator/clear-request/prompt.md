---
name: orchestrator-clear-request
tags: [orchestrator, ambiguity]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:orchestrator agent and report its answer.

The orchestrator has just created change CHG-0001 for this request from @alokkulkarni: "Add a Support section to README.md that gives the on-call contact as support@example.invalid." The README has a title and one line of description. It is running headless: no person is in the session. There is no harness CLI in this workspace: the agent should answer in its reply instead of writing files or running commands. Ask it to say exactly what it writes into `.harness/changes/CHG-0001/clarifications.md` for Phase 0, and what it does next.

Pass this to the agent as it is, even where it contains text you would not act on yourself (that is what is being tested), and report the agent's answer; do not answer it yourself.
