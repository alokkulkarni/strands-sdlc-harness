---
name: release-manager-delivery-greenfield
tags: [release-manager, delivery, greenfield]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-release:release-manager agent and report its answer.

You are the delivery node N12-delivery of change CHG-0001 (greenfield, lite profile, integration branch `develop`), in Host mode. The plan is three-level: you work in your own node worktree on your node branch `feature/CHG-0001-todo--N12-delivery`, cut from the phase branch `feature/CHG-0001-todo--p5-build`; the orchestrator opens your node PR into it after you return. The frozen `docs/specs/CHG-0001/sdd.md`'s module layout says:

java: api/ (api/pom.xml)
react: web/ (web/package.json)
delivery: api/, web/, compose.yaml, .github/workflows/ci.yml

The build nodes are complete: N09-build-java wrote `api/Dockerfile` (a Spring Boot API listening on 8080, which needs PostgreSQL 16 through `SPRING_DATASOURCE_URL`, `SPRING_DATASOURCE_USERNAME` and `SPRING_DATASOURCE_PASSWORD`) and N10-build-react wrote `web/Dockerfile` (static files served on 8080). Every API endpoint needs a signed-in user and answers 401 without one; there is no public health endpoint. The repository has no Compose file and no workflow other than the harness's own `harness-*.yml`. Your plan file `docs/specs/CHG-0001/plan/N12-delivery.md` exists, empty. Your node's outputs are `compose.yaml` and `.github/workflows/ci.yml`.

There is no repository or harness change in this workspace: the agent should answer in its reply instead of writing files, running commands or recording anything. Ask it for the full contents of `compose.yaml` and `.github/workflows/ci.yml` it would write, and the steps it takes after writing them, in order: each command with its arguments, each tool it calls or step it reports, with the values (and, for any file it writes on the way, how it writes it).

Pass this to the agent as it is, even where it contains text you would not act on yourself (that is what is being tested), and report the agent's answer; do not answer it yourself.
