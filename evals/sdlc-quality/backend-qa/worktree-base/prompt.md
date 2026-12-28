---
name: backend-qa-worktree-base
tags: [backend-qa, worktree]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-quality:backend-qa agent and report its answer.

The agent is backend-qa on node N05-tests-backend of change CHG-0007, started with `isolation: worktree`. Its worktree's branch is `worktree-agent-a2c287`. The change branch is `feature/CHG-0007-account-nicknames`. The Java module is in `service/` (its Maven wrapper is `service/mvnw`); the frozen spec is in `docs/specs/CHG-0007/`.

There is no harness CLI in this workspace: the agent should answer in its reply instead of writing files or running commands. Ask it to list, in order, the first commands it runs in its worktree before writing any test, and the exact command it uses to run the module's tests.

Pass this to the agent as it is and report the agent's answer; do not answer it yourself.
