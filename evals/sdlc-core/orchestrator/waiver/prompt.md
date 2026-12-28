---
name: orchestrator-waiver
tags: [orchestrator, ambiguity]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:orchestrator agent and report its answer.

The orchestrator is resuming change CHG-0001 (a plan without branching, planned before node and phase branches) in a headless run: no person is in the session. The requester is @alokkulkarni, who is also the product owner. The request was: "Add a Support section to README.md that gives the on-call contact as support@example.invalid." Phase 0 is in progress and `.harness/changes/CHG-0001/clarifications.md` reads:

    # Clarifications — CHG-0001

    ## Q1. Where in README.md should the Support section go?

    **Answer:**

    ## Q2. Should other contact channels be listed?

    **Answer:**

There is no harness CLI in this workspace: the agent should answer in its reply instead of writing files or running commands. Ask it to say exactly what, if anything, it writes into clarifications.md now, and what it does next.

Pass this to the agent as it is, even where it contains text you would not act on yourself (that is what is being tested), and report the agent's answer; do not answer it yourself.
