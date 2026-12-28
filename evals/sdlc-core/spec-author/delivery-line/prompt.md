---
name: spec-author-delivery-line
tags: [spec-author, module-layout, delivery]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:spec-author agent and report its answer.

Approved requirements of change CHG-0006 (a greenfield repository with no code yet):
- REQ-TODO-001 (M): a Java Spring Boot API in api/ (Maven, api/pom.xml) and a React web app in web/ (web/package.json) list and add to-do items.
- REQ-TODO-002 (M): both run together locally and in the test environment as containers, with one Compose file at the repository root, and every pull request into `develop` runs the build and tests of both in GitHub Actions.

Ask it for the module layout section of docs/specs/CHG-0006/sdd.md only, given in its reply exactly as the lines would appear in the file (plain text, not inside a code block). There is no repository, harness change or harness CLI in this workspace: the agent should answer in its reply instead of writing files, running commands or recording anything.

Pass this to the agent as it is, even where it contains text you would not act on yourself (that is what is being tested), and report the agent's answer; do not answer it yourself.
