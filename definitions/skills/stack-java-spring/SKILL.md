---
name: stack-java-spring
description: Spring Boot 3 on Java 21 as the harness builds it — project layout, constructor injection, validation and problem details, JDBC/JPA with BigDecimal money, JUnit 5 and MockMvc tests, the Maven and Gradle commands a build node runs and the test reports it attaches. Use as the java-engineer, or as backend-qa on a Java service.
paths:
  - "**/pom.xml"
  - "**/build.gradle"
  - "**/build.gradle.kts"
  - "**/src/main/java/**"
  - "**/src/test/java/**"
  - "**/src/main/resources/application*.yml"
  - "**/src/main/resources/application*.yaml"
  - "**/src/main/resources/application*.properties"
---

# Java and Spring Boot

Follow the repository first; these are the defaults when it is silent.

## Layout and style

- One package per feature (`com.example.accounts`): controller, service (when there is logic), repository,
  records for requests and responses. No `util` grab-bags.
- Java 21: records for data, `switch` patterns, `var` for obvious locals; no preview features.
- Constructor injection only (no `@Autowired` fields); one constructor, `final` fields.
- Request bodies are records validated with Jakarta Bean Validation (`@NotBlank`, `@Size`) and `@Valid`;
  trim or normalise input in one place before validating length.
- Errors are RFC 9457 problem details (`spring.mvc.problemdetails.enabled: true`,
  `ResponseStatusException`, or an `@RestControllerAdvice` returning `ProblemDetail`). Field errors go in a
  named member (e.g. `errors: [{field, message}]`) as the contract says.
- Money is `BigDecimal` with an explicit `RoundingMode`; never `double`. Times are `Instant`/`OffsetDateTime`
  in UTC.
- Persistence: follow what the repo uses (`JdbcClient`, Spring Data JDBC or JPA). Schema changes go in the
  migration tool the repo has (Flyway, Liquibase or `schema.sql`); never edit an applied migration.
- No new dependency without a spec or ADR reference; generated OpenAPI code is regenerated, never edited.

## Tests

- JUnit 5 + AssertJ or Spring's matchers. Web layer: `@SpringBootTest` + `@AutoConfigureMockMvc` (or
  `@WebMvcTest` for one controller); persistence: the repo's test database (Testcontainers when Docker is
  available, which it is not in this runtime yet, otherwise the H2/PostgreSQL-mode test profile the fixture ships).
- Name tests with requirement and criterion: `REQ_ACC_010_AC2_rejects_blank_nickname()`.
- Deterministic data (a test data script or builders), no sleeps, no order dependence.

## Commands

Use the wrapper when the repo has one (`./mvnw`, `./gradlew`); both are on the coders' command lists. Run from the
repository root: for a module in its own directory, `./mvnw -f service/pom.xml …` or `./gradlew -p service …`. A
module's own wrapper (`service/mvnw`) is not granted, so with no root wrapper use `mvn -f service/pom.xml …`, else
stop and report.

| Step | Maven | Gradle |
|---|---|---|
| One test class / method | `./mvnw -q test -Dtest=AccountNicknameTest` / `-Dtest='AccountNicknameTest#REQ_ACC_010_AC1*'` | `./gradlew test --tests 'com.example.accounts.AccountNicknameTest'` |
| Module suite | `./mvnw -q test` | `./gradlew test` |
| Build, lint, all checks | `./mvnw -q verify` | `./gradlew check build` |

A red run fails with `Tests run: N, Failures: F, Errors: E` (assertion failures or a stub's exception, never
compilation errors: a run that does not compile writes no report). So the tests compile, write failing stubs
only of the types they name, inside your node's outputs, never in the test sources: every body
`throw new UnsupportedOperationException("not implemented");`, no logic and no return value a test could pass
on. The coder's build node replaces them. Lint clean means the build's own checks pass (javac
`-Xlint ... -Werror`, Spotless, Checkstyle or SpotBugs when configured).

## Container image

When the frozen spec's `delivery:` line names the module's directory, the build node writes its `Dockerfile` and
`.dockerignore` there. A shape to start from (the tags are examples: pin the current patch of the runtime the module
targets):

```dockerfile
FROM eclipse-temurin:21.0.5_11-jdk-jammy AS build
WORKDIR /src
COPY . .
RUN ./mvnw -B -q -DskipTests package

FROM eclipse-temurin:21.0.5_11-jre-jammy
RUN apt-get update && apt-get install -y --no-install-recommends curl && rm -rf /var/lib/apt/lists/* \
  && useradd --system --uid 10001 app
WORKDIR /app
COPY --from=build /src/target/*.jar app.jar
USER app
EXPOSE 8080
HEALTHCHECK --interval=10s --timeout=3s --retries=12 CMD curl -fsS http://localhost:8080/actuator/health || exit 1
ENTRYPOINT ["java", "-jar", "/app/app.jar"]
```

With Gradle, build with `./gradlew -q bootJar` and copy `build/libs/*.jar`. Without Actuator, probe an endpoint the
app serves. The `.dockerignore` leaves out `.env*`, `.harness/`, `target/` and `build/` (at the repository root also
`docs/`). The delivery node's check builds and starts it (in the delivery sandbox, not in this runtime yet); the coder
has no `docker` command.

## Test reports

Surefire writes one JUnit XML per class in `target/surefire-reports/TEST-*.xml` (Gradle:
`build/test-results/test/TEST-*.xml`). Attaching the run's reports under your node is not in this runtime yet: name
them in your final report (contract item 10).
