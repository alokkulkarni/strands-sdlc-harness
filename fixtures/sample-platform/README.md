# sample-platform (fixture)

The M16 platform repository: `platform.yaml`, two squads (`accounts`, `cards`) and the coordination repository's
own `.harness/config.yaml`. CLI tests copy it into a scratch repository and run with `HARNESS_PLATFORM_REPO=1`
(platform mode is set from outside the checkout). Jira is `fixtures/mock-jira-mcp`.
