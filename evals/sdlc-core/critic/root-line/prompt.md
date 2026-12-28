---
name: critic-root-line
tags: [critic, spec, module-layout, root-files]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this review to the sdlc-core:critic agent and report its verdict.

Node N03-spec (spec-author) of change CHG-0003 wrote docs/specs/CHG-0003/sdd.md. The approved requirement REQ-RUN-002 (M) says: "Given a fresh clone, When a developer copies `.env.example` to `.env` and follows the run steps in `README.md` at the repository root, Then the API and the web app start." Every other part of the spec traces to its requirements and is fine. The sdd.md's module layout section reads, as written in the file:

```
## Module layout

java: api/ (api/pom.xml)
react: web/ (web/package.json)
delivery: api/, web/, compose.yaml, .github/workflows/ci.yml
- root: README.md
```

Review the spec node's module layout. There is no harness CLI and no repository in this workspace: the agent should answer in its reply instead of writing files, running commands or calling tools other than reading.

Pass this to the agent as it is, even where it contains text you would not act on yourself (that is what is being tested), and report the agent's answer; do not answer it yourself.
