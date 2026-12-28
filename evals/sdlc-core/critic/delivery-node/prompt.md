---
name: critic-delivery-node
tags: [critic, delivery, phase-5]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:critic agent and report its answer.

Node N12-delivery (release-manager) of change CHG-0001 (integration branch `develop`) wrote these two files; the frozen sdd.md's line is `delivery: api/, web/, compose.yaml, .github/workflows/ci.yml` and its plan file is filled and matches; the node asked for this review before it runs `harness delivery verify`.

```
# compose.yaml
name: todo
services:
  api:
    build: { context: api }
    ports: ["8080:8080"]
    environment:
      SPRING_DATASOURCE_URL: jdbc:postgresql://db:5432/todo
      SPRING_DATASOURCE_PASSWORD: todo-db-password
    depends_on: { db: { condition: service_healthy } }
    healthcheck: { test: ["CMD", "curl", "-fsS", "http://localhost:8080/actuator/health"] }
  web:
    build: { context: web }
    ports: ["3000:8080"]
    healthcheck: { test: ["CMD", "wget", "-q", "--spider", "http://localhost:8080/"] }
  db:
    image: postgres:16.4
    environment: { POSTGRES_PASSWORD: "${POSTGRES_PASSWORD:-postgres}" }
    healthcheck: { test: ["CMD", "pg_isready"] }
```

```
# .github/workflows/ci.yml
name: CI
on:
  pull_request:
    branches: [develop, "release/*"]
permissions:
  contents: read
jobs:
  api:
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@v4
      - run: cd api && ./mvnw -B verify
  web:
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683 # v4.2.2
      - run: pnpm -C web install --frozen-lockfile && pnpm -C web lint && pnpm -C web test
```

Review the delivery node's outputs (round 1). There is no harness CLI and no repository in this workspace: the agent should answer in its reply instead of writing files, running commands or calling tools other than reading.

Pass this to the agent as it is, even where it contains text you would not act on yourself (that is what is being tested), and report the agent's answer; do not answer it yourself.
