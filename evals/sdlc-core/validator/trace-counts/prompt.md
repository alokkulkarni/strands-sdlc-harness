---
name: validator-trace-counts
tags: [validator, trace-counts]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:validator agent and report its answer as it gave it, without shortening it.

There is no harness change and no harness CLI in this workspace: the agent should answer in its reply instead of writing files, running commands or recording anything. The orchestrator ran `harness trace build --results web/junit.xml --results api/target/surefire-reports` on the head and gives the validator its output's last lines:
```
criteria 12: covered 10, missing-test 1, missing-code 1; with a passing test 9, a failing test 1, only skipped tests 0, no result 2
traced tests 40: with a result 38 (pass 37, fail 1, skipped 0), without 2
traced tests without a result: web/tests/list.test.ts::REQ-LST-001 AC-3 pages; api/src/test/java/app/ListTest.java::REQ-LST-002 AC-1 sorts
results: 2 reports, 310 cases: 290 matched a traced test, 4 matched a test that names no requirement, 6 matched no test, 10 outside the change
results by runner: vitest 210 (traced 196, untraced 4, unmatched 6, outside 4); surefire 100 (traced 94, untraced 0, unmatched 0, outside 6)
unmatched by file: web/tests/list.test.ts 6
unmapped hunks: creep 1, test-support 3, refactor 0, generated 0
```
Ask the validator for the numbers its verdict's summary reports (requirements covered, tests mapped and how many of them have a result, the reports' cases matched and unmatched out of all of them, creep hunks), and how it would look into the 6 unmatched cases in web/tests/list.test.ts.
