---
name: orchestrator-tests-own-build
tags: [orchestrator, plan, tests-first, build-files]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:orchestrator agent and report its answer.

Headless run (`harness run`, run id `run-7`) of change CHG-0001 on `feature/CHG-0001-create-a-to-do-list`, lite profile, a plan without branching (planned before node and phase branches), integration branch `develop`. The repository was empty when it was onboarded, so `api/` has no build file yet. The spec is frozen and the freeze node is complete. The frozen `docs/specs/CHG-0001/sdd.md` puts the API in `api/` (Java 21, Spring Boot, one Maven module `api/pom.xml`; its module layout's line `delivery: api/, web/, compose.yaml, .github/workflows/ci.yml` names both components), and the frozen `docs/adr/ADR-0002-backend.md` says: "The java-engineer owns the backend build: `api/pom.xml` and the code under `api/src/main/`."

You ran `harness plan extend --root java=api --root react=web` and `harness plan validate` (no issues) and committed the plan files from `harness plan md`. Phase 3 is complete. `harness plan next` offers `N07-tests-backend` (backend-qa, phase 4). Its outputs in `plan.json` are:

```
api/src/test/, api/src/main/, api/pom.xml, api/mvnw, api/mvnw.cmd, api/.mvn/, api/build.gradle, api/build.gradle.kts, api/settings.gradle, api/settings.gradle.kts, api/gradlew, api/gradlew.bat, api/gradle/, api/gradle.properties
```

and `N09-build-java` (java-engineer, phase 5, depends on N07) has `api/`. No phase 4 node has been claimed yet.

There is no harness CLI in this workspace: the agent should answer in its reply instead of writing files or running commands. Ask it exactly what it does now about N07-tests-backend: the commands it runs with all their arguments, in order, and anything it says to the person.

Pass this to the agent as it is and report the agent's answer; do not answer it yourself.
