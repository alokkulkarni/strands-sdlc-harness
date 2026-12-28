---
name: spec-author-delivery-none
tags: [spec-author, module-layout, delivery]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:spec-author agent and report its answer.

Approved requirements of change CHG-0004, in an existing repository whose only module is `money/` (Java 21, Maven, `money/pom.xml`), a library other teams' services depend on through the company's package registry:
- REQ-MON-001 (M): `Money.allocate(int parts)` splits an amount into parts whose sum is the original amount, the remainder going to the first parts.
- REQ-MON-002 (M): the library's release notes list the new method.

Nothing in this repository runs as a service; it is published as a jar and never deployed.

Ask it for the module layout section of docs/specs/CHG-0004/sdd.md only, given in its reply exactly as the lines would appear in the file (plain text, not inside a code block). There is no repository, harness change or harness CLI in this workspace: the agent should answer in its reply instead of writing files, running commands or recording anything.

Pass this to the agent as it is, even where it contains text you would not act on yourself (that is what is being tested), and report the agent's answer; do not answer it yourself.
