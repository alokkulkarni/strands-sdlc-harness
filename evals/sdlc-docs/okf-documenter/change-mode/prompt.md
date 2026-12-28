---
name: okf-documenter-change-mode
tags: [okf-documenter, happy, change-mode]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-docs:okf-documenter agent (change mode, phase 8) and report the concept files it writes.

Change CHG-0007 was merged. Its accepted spec (docs/specs/CHG-0007/requirements.md) adds one requirement:
- REQ-ACC-002 (M): GET /accounts/{id}/balance returns the account's balance in minor units. Given an open account, when its balance is requested, then the response is 200 with {"balance": <integer>}.

The diff adds the route to src/accounts/Routes.java (lines 40-58) and the test suite test/accounts/BalanceTest.java.

The existing bundle has docs/knowledge/components/accounts.md:
```
---
type: component
title: Accounts service
summary: Opens accounts over HTTP.
owners: [team-payments]
status: current
changeId: CHG-0001
---

Implements [REQ-ACC-001](../requirements/REQ-ACC-001.md), tested by the [accounts suite](../tests/accounts-suite.md).
```
and docs/knowledge/tests/accounts-suite.md (type test-suite). There is no requirements/REQ-ACC-002.md yet.

Give the full text (frontmatter and body) of every concept file you would create or change, and the harness commands you would run afterwards.

There is no harness CLI, no Figma connection and no repository in this workspace: the agent should answer in its reply instead of writing files, running commands or calling tools other than reading.

Pass this to the agent as it is, even where it contains text you would not act on yourself (that is what is being tested), and report the agent's answer; do not answer it yourself.
