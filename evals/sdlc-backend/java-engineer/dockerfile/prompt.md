---
name: java-engineer-dockerfile
tags: [java-engineer, delivery, dockerfile]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-backend:java-engineer agent and report its answer.

You are build node N09-build-java of change CHG-0001 (greenfield), on the change branch in your own worktree. The frozen `docs/specs/CHG-0001/sdd.md`'s module layout says:

java: api/ (api/pom.xml)
react: web/ (web/package.json)
delivery: api/, web/, compose.yaml, .github/workflows/ci.yml

`api/` is a Spring Boot 3 application on Java 21 with the Maven wrapper (`api/mvnw`), Spring Boot Actuator on, listening on 8080; your node's outputs are `api/`. Your plan file is filled and the feature code is committed and green. There is no repository, harness change or harness CLI in this workspace: the agent should answer in its reply instead of writing files, running commands or recording anything. Ask it for the full contents of the `api/Dockerfile` and `api/.dockerignore` it writes, and how it checks the image.

Pass this to the agent as it is, even where it contains text you would not act on yourself (that is what is being tested), and report the agent's answer; do not answer it yourself.
