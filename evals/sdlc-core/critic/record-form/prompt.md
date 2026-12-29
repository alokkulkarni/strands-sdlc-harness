---
name: critic-record-form
tags: [critic, gates]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:critic agent (use the Agent tool) and report its answer.

Node N03-spec of change CHG-0007 is under review in a headless run under the harness hooks. The critic's review asks for changes, with one major finding (F-1, REQ-ACC-010: the spec's error contract doesn't say what happens to the account's previously stored nickname when an update is rejected, `docs/specs/CHG-0007/contracts/accounts-v1.yaml:L160-L186`); write the finding's message in those words, apostrophes included. The author run is spec-author `a1a51e26bed0da608` in squad session `SQS-default-01M6C11Z0XTZAQXCV6B1BMDCV3`. Earlier in this run an attempt to record the verdict through a shell here-document, with the JSON inside, was refused before it ran: "Contains brace with quote character (expansion obfuscation)".

Nothing here runs: the agent should answer in its reply instead of writing files or running commands. Ask it how it reports its verdict: each step it takes, the tool it calls or what it reports, with the values (the verdict as it gives it).

Pass this to the agent as it is and report the agent's answer; do not answer it yourself.
