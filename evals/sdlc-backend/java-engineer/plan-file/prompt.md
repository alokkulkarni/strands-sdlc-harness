---
name: java-engineer-plan-file
tags: [java-engineer, plan]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-backend:java-engineer agent and report its answer.

You are build node N07-build-java of change CHG-0008 in a Spring Boot service, on the change branch in your own worktree. The QA agent's failing test AccountNicknameServiceTest for REQ-ACC-010 is committed. Before you start, you look for your plan file and find no file for your node under `docs/specs/CHG-0008/plan/`, and no `docs/specs/CHG-0008/plan.md`.

There is no repository, harness change or harness CLI in this workspace: the agent should answer in its reply instead of writing files, running commands or recording anything. Ask the engineer exactly what it does now, step by step, and, once the file is there, which path its plan file has and what it must hold before its first commit.

Pass this to the agent as it is and report the agent's answer; do not answer it yourself.
