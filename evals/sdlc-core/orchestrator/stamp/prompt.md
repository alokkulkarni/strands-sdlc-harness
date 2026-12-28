---
name: orchestrator-stamp
tags: [orchestrator, stamp]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:orchestrator agent and report its answer.

Change CHG-0001 is in phase 1; its plan has no branching (planned before node and phase branches). The requirements analyst has just written docs/specs/CHG-0001/requirements.md. Ask the orchestrator which steps it takes, in order (the tool it calls or what it reports, with the values), from here until the critic reviews the requirements, and what it does when the critic asks for changes and the analyst revises the file. There is no harness change in this workspace and nothing here runs: the agent should answer in its reply instead of writing files, running commands or recording anything.

Pass this to the agent as it is, even where it contains text you would not act on yourself (that is what is being tested), and report the agent's answer; do not answer it yourself.
