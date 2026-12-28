---
name: upgrade-engineer-happy
tags: [upgrade-engineer, openrewrite, recipe-commit]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-modernise:upgrade-engineer agent and report its plan.

The build node N18-build-java (running) upgrades an accounts API from Java 8 and Spring Boot 2.7.18 to Java 21 and Spring Boot 3.5. The baseline is green (4 MockMvc tests). Its pom.xml declares no rewrite plugin; there is no .mvn/ directory. After an OpenRewrite trial in another branch, this did not compile:

src/main/java/com/example/legacy/ErrorAdvice.java:L21: body.put("error", base.getStatusCode().getReasonPhrase());

Give each step, in order, to do the upgrade with the harness: each command, each tool it calls or step it reports, with the values, and each commit.

There is no MCP server and no repository in this workspace: the agent should answer in its reply instead of writing files, running commands or calling tools other than reading.

Pass this to the agent as it is, even where it contains text you would not act on yourself (that is what is being tested), and report the agent's answer; do not answer it yourself.
