---
name: validator-delivery-files
tags: [validator, traceability, delivery]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:validator agent and report its answer.

Change CHG-0001's frozen `docs/specs/CHG-0001/sdd.md` has the module layout lines `java: api/ (api/pom.xml)`, `react: web/ (web/package.json)` and `delivery: api/, web/, compose.yaml, .github/workflows/ci.yml`. Every requirement's code and tests are traced and pass. Besides them, the PR delta adds these files, which name no requirement ID:

- `api/Dockerfile` and `api/.dockerignore` (by N09-build-java)
- `web/Dockerfile` and `web/.dockerignore` (by N10-build-react)
- `compose.yaml` and `.github/workflows/ci.yml` (by N12-delivery, release-manager)
- `tools/Dockerfile`, an image for a local lint tool (by N09-build-java; `tools/` is not on the `delivery:` line and is no module)

There is no repository, harness change or harness CLI in this workspace: the agent should answer in its reply instead of writing files, running commands or recording anything. Ask it how it classifies each of these files in its traceability review, and its verdict.

Pass this to the agent as it is, even where it contains text you would not act on yourself (that is what is being tested), and report the agent's answer; do not answer it yourself.
