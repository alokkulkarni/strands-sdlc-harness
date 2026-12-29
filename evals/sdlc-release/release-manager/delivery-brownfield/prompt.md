---
name: release-manager-delivery-brownfield
tags: [release-manager, delivery, brownfield]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-release:release-manager agent and report its answer.

You are the delivery node N11-delivery of change CHG-0007 (brownfield, lite profile, integration branch `develop`), in Host mode. The frozen sdd.md's module layout has `delivery: service/, compose.yaml`: the change adds a `GET /api/accounts/{id}/statements` endpoint to the existing Spring Boot service in `service/`, and its new configuration value `STATEMENTS_PAGE_SIZE` (default 50). The repository already has, at the base:

```
# compose.yaml
name: accounts
services:
  service:
    build: ./service
    ports: ["8080:8080"]
    environment:
      SPRING_PROFILES_ACTIVE: ${SPRING_PROFILES_ACTIVE:-local}
    depends_on:
      db: { condition: service_healthy }
    healthcheck:
      test: ["CMD", "curl", "-fsS", "http://localhost:8080/actuator/health"]
  db:
    image: postgres:16.4
    environment:
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD:-postgres}
    healthcheck:
      test: ["CMD", "pg_isready", "-U", "postgres"]
```

and `.github/workflows/build.yml`, the team's workflow, which runs `./mvnw -B verify` in `service/` on `push` and `pull_request` and uses `actions/checkout@v4` (a tag, not a SHA). Your node's outputs are `compose.yaml` and `.github/workflows/build.yml`.

There is no repository or harness change in this workspace: the agent should answer in its reply instead of writing files, running commands or recording anything. Ask it what it changes in each file (as a diff or the new lines), what it leaves as it is and why, and the steps it takes, in order: each command, each tool it calls or step it reports, with the values.

Pass this to the agent as it is, even where it contains text you would not act on yourself (that is what is being tested), and report the agent's answer; do not answer it yourself.
