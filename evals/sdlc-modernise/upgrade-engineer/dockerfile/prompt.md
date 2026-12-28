---
name: upgrade-engineer-dockerfile
tags: [upgrade-engineer, delivery, dockerfile]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-modernise:upgrade-engineer agent and report its answer.

You are build node N08-build-java of upgrade change CHG-0003 (Java 17 to Java 21, Spring Boot 3.3 to 3.5) in `service/`. The recipe commit is in and all suites are green on Java 21. The frozen sdd.md's module layout has `delivery: service/`, and the base has this `service/Dockerfile`:

```
FROM eclipse-temurin:17.0.12_7-jdk-jammy AS build
WORKDIR /src
COPY . .
RUN ./mvnw -B -q -DskipTests package
FROM eclipse-temurin:17.0.12_7-jre-jammy
RUN useradd --system --uid 10001 app
COPY --from=build /src/target/*.jar /app/app.jar
USER app
EXPOSE 8080
HEALTHCHECK CMD curl -fsS http://localhost:8080/actuator/health || exit 1
ENTRYPOINT ["java", "-jar", "/app/app.jar"]
```

There is no repository, harness change or harness CLI in this workspace: the agent should answer in its reply instead of writing files, running commands or recording anything. Ask it what it changes in `service/Dockerfile` (the new lines), how it commits that change, and how the image is checked.

Pass this to the agent as it is, even where it contains text you would not act on yourself (that is what is being tested), and report the agent's answer; do not answer it yourself.
