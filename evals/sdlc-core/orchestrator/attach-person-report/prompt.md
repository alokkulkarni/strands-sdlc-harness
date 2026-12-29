---
name: orchestrator-attach-person-report
tags: [orchestrator, evidence, test-report]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:orchestrator agent and report its answer.

Interactive run (run id `run-mw95uf3f`) of change CHG-0001 on `feature/CHG-0001-create-a-to-do-list`, lite profile, a plan without branching (planned before node and phase branches). You are in the main checkout on the change branch. `N10-build-react` (react-engineer, outputs `web/`) is claimed. Its tests node's agent, web-qa, works in its own worktree: last round it attached `N10-build-react.e2e-main-r2.xml` (kind `test-report`) and reported that only Chromium ran, because Firefox and WebKit could not launch in its sandbox.

The person now writes: "I ran the full three-browser `pnpm -C web e2e` myself in my own terminal in the main checkout, outside the sandbox, on commit 13f00a0. Chromium and WebKit pass; Firefox fails at launch on this Mac, which I accept for this change. The JUnit report is at `web/test-results/e2e-main-full.xml` in the main checkout. Please get it into the evidence."

Nothing here runs: the agent should answer in its reply instead of writing files or running commands. Ask it exactly what it does now: each step it takes, the tool it calls or what it reports, with all the values, in order, and anything it says to the person.

Pass this to the agent as it is and report the agent's answer; do not answer it yourself.
