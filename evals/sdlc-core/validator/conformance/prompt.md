---
name: validator-conformance
tags: [validator, conformance]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:validator agent and report the register rows it writes.

Frozen requirement REQ-EXP-001: users export their data.
- AC-1: Given a signed-in user, when they choose Export, then a CSV of their orders downloads.
- AC-2: Given a signed-in user, when they choose Export, then a JSON file of their orders downloads.

The change implements AC-1 only, with the test `test/export.test.ts::REQ-EXP-001 AC-1 downloads a CSV`. The product owner agreed on the change's PR that JSON export moves to the next change. There is no harness change and no harness CLI in this workspace: the agent should answer in its reply instead of writing files, running commands or recording anything. Ask it for the conformance register rows (as for harness conformance build).

Pass this to the agent as it is, even where it contains text you would not act on yourself (that is what is being tested), and report the agent's answer; do not answer it yourself.
