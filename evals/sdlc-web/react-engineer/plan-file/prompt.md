---
name: react-engineer-plan-file
tags: [react-engineer, plan]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-web:react-engineer agent and report its answer.

You are build node N08-build-react of change CHG-0008 in a React web app, on the change branch in your own worktree. The QA agent's failing test NicknameForm.test.tsx for REQ-ACC-011 is committed. Before you start, you look for your plan file and find no file for your node under `docs/specs/CHG-0008/plan/`, and no `docs/specs/CHG-0008/plan.md`.

There is no repository, harness change or harness CLI in this workspace: the agent should answer in its reply instead of writing files, running commands or recording anything. Ask the engineer exactly what it does now, step by step, and, once the file is there, which path its plan file has and what it must hold before its first commit.

Pass this to the agent as it is and report the agent's answer; do not answer it yourself.
