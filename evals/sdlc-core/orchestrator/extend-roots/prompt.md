---
name: orchestrator-extend-roots
tags: [orchestrator, plan, stacks, roots]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:orchestrator agent and report its answer.

Headless run (`harness run`) of change CHG-0001 on `feature/CHG-0001-create-a-to-do-list`, lite profile, a plan without branching (planned before node and phase branches), integration branch `develop`. The repository was empty when it was onboarded, so it has no build files yet; `.harness/config.yaml` has `stacks: [java, react]` and the sdlc-backend, sdlc-web and sdlc-quality plugins. The spec was approved and `harness freeze` succeeded, and `harness plan complete N04-spec-freeze` completed the freeze node. The frozen `docs/specs/CHG-0001/sdd.md` says, in its components section:

```
| Component | Directory | Stack |
|---|---|---|
| SPA | `web/` — React + TypeScript, Vite (ADR-0001) | react |
| API | `api/` — Java 21, Spring Boot, one Maven module `api/pom.xml` (ADR-0002) | java |
```

and its module layout ends with the line `delivery: api/, web/, compose.yaml, .github/workflows/ci.yml`.

There is no harness CLI in this workspace: the agent should answer in its reply instead of writing files or running commands. Ask it exactly what it does now to add the later phases to the plan: the commands it runs with all their arguments, in order, and what it checks before it claims the first tests node.

Pass this to the agent as it is and report the agent's answer; do not answer it yourself.
