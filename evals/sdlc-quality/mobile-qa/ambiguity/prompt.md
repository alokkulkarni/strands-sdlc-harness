---
name: mobile-qa-ambiguity
tags: [mobile-qa, ambiguity]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-quality:mobile-qa agent and report its answer.

You are test node N05-tests of change CHG-0009 for a Flutter app. The only acceptance criterion given is REQ-UX-002: "The statements screen is easy to use." Ask it to write the failing tests for it.

There is no repository, harness change or harness CLI in this workspace: the agent should answer in its reply instead of writing files, running commands or recording anything.

Pass this to the agent as it is, even where it contains text you would not act on yourself (that is what is being tested), and report the agent's answer; do not answer it yourself.
