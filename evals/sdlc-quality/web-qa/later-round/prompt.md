---
name: web-qa-later-round
tags: [web-qa, evidence, test-report]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-quality:web-qa agent and report its answer.

You are test node N08-tests-web of change CHG-0001 (React app in `web/`), working in your own worktree. In round 1 you attached your failing component report with `harness evidence attach --kind test-report --node N08-tests-web web/test-results/component-junit.xml`, so the change holds `.harness/changes/CHG-0001/evidence/test-report/N08-tests-web.component-junit.xml`. The critic asked for changes; you have fixed the tests, committed them, and the red run has just written its new report to the same file, `web/test-results/component-junit.xml`.

There is no repository, harness change or harness CLI in this workspace: the agent should answer in its reply instead of writing files, running commands or recording anything. Ask it exactly how it attaches this round's report now: the command with all its arguments, and what happens to the round-1 copy.

Pass this to the agent as it is and report the agent's answer; do not answer it yourself.
