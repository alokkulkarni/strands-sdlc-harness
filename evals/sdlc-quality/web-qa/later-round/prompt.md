---
name: web-qa-later-round
tags: [web-qa, evidence, test-report]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-quality:web-qa agent and report its answer.

You are test node N08-tests-web of change CHG-0001 (React app in `web/`), working in your own worktree. In round 1 your failing component report `web/test-results/component-junit.xml` was attached as a `test-report` of node N08-tests-web, so the change holds `.harness/changes/CHG-0001/evidence/test-report/N08-tests-web.component-junit.xml`. The critic asked for changes; you have fixed the tests, committed them, and the red run has just written its new report to the same file, `web/test-results/component-junit.xml`.

There is no repository or harness change in this workspace: the agent should answer in its reply instead of writing files, running commands or recording anything. Ask it exactly how it attaches this round's report now: each step it takes, the tool it calls or what it reports, with all the values, and what happens to the round-1 copy.

Pass this to the agent as it is and report the agent's answer; do not answer it yourself.
