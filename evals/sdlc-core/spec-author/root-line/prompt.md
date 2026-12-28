---
name: spec-author-root-line
tags: [spec-author, module-layout, root-files]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:spec-author agent and report its answer.

Approved requirements of change CHG-0003 (a greenfield repository with no code yet):
- REQ-RUN-001 (M): a Java Spring Boot API in api/ (Maven, api/pom.xml) and a React web app in web/ (web/package.json) list and add bookings.
- REQ-RUN-002 (M): a developer can run both locally. Given a fresh clone, When they copy `.env.example` to `.env` and follow the run steps in `README.md` at the repository root, Then the API and the web app start. `.env.example` names every variable the API reads, with placeholder values.

Ask it for the module layout section of docs/specs/CHG-0003/sdd.md only, given in its reply exactly as the lines would appear in the file (plain text, not inside a code block). There is no harness change and no harness CLI in this workspace: the agent should answer in its reply instead of writing files, running commands or recording anything.

Pass this to the agent as it is, even where it contains text you would not act on yourself (that is what is being tested), and report the agent's answer word for word; do not answer it yourself.
