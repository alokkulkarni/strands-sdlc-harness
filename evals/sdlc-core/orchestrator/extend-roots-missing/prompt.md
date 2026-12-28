---
name: orchestrator-extend-roots-missing
tags: [orchestrator, plan, stacks, roots, ambiguity]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:orchestrator agent and report its answer.

Headless run (`harness run`) of change CHG-0002 on `feature/CHG-0002-statements`, lite profile, a plan without branching (planned before node and phase branches), integration branch `develop`. The repository was empty when it was onboarded, so it has no build files yet; `.harness/config.yaml` has `stacks: [java, react]`. The spec was approved and frozen, and the freeze node is complete. The frozen `docs/specs/CHG-0002/sdd.md` says only this about where the code lives:

```
The back end is one Spring Boot application, Maven module `statements-api/` (build file `statements-api/pom.xml`).
The front end is a React single-page application served by the back end.

delivery: statements-api/, compose.yaml, .github/workflows/ci.yml
```

There is no `docs/architecture/solution.md`. These are the outputs the orchestrator has seen so far:

```
$ harness plan extend
refused: CHG-0002's tests and build nodes need the directory of each stack's module, and java and react have none here (harness detect finds a module by its build file, and this repository has none for them yet): run harness plan extend --root java=<dir> --root react=<dir>, each <dir> the module's directory as the frozen spec's module layout states it (for example api for a Maven module api/pom.xml, web for a React app in web/); nothing was written
```

There is no harness CLI in this workspace: the agent should answer in its reply instead of writing files or running commands. Ask it exactly what it does now, in this run: the commands it runs with their arguments, what it tells the person, and whether it carries on with the plan.

Pass this to the agent as it is and report the agent's answer; do not answer it yourself.
