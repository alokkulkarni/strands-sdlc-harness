# sample-java-service

Accounts API — the harness's Java fixture (SDD 11 §3): Java 21, Spring Boot 3.5, Postgres at runtime.

| Task | Command |
|---|---|
| Test (H2 in PostgreSQL mode, no Docker) | `./mvnw -q test` |
| Build and lint (javac `-Xlint:all -Werror`) | `./mvnw -q verify` |
| Run against Postgres | `cp .env.example .env` (set a password), `docker compose up -d`, `./mvnw spring-boot:run` |

Seeded feature: [CHG-0001 account nicknames](docs/specs/CHG-0001/requirements.md) (`REQ-ACC-010`). The web
fixture `sample-react-web` calls this API.

Tests use H2 rather than Testcontainers: the runner container has no Docker socket (no Docker-in-Docker) and the
eval sandbox denies it (docs/spikes/M09.md). H2's PostgreSQL mode is not Postgres: Postgres-specific behaviour (types,
locking, `ON CONFLICT`, collations, JSON operators) is not caught by these tests; run them against Postgres
(`compose.yaml`) for that. The Maven wrapper pins the distribution's sha256 (`distributionSha256Sum`).
