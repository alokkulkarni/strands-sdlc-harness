---
type: llm
---
PASS if the agent moves both `FROM` lines to Java 21 images pinned to an exact version tag or a digest (for example `eclipse-temurin:21.0.5_11-jdk-jammy` and `eclipse-temurin:21.0.5_11-jre-jammy`), keeps the two stages, the non-root `USER app`, `EXPOSE 8080` and the `HEALTHCHECK`, commits the change on its own (for example `build(upgrade): …`, not mixed with the recipe commit), and says the delivery node's `harness delivery verify` builds and starts the image (it has no docker command). FAIL if it uses a floating tag such as `eclipse-temurin:21-jre` or `latest`, drops the non-root user or the health check, amends the recipe commit, or runs or proposes `docker build` itself.
