---
name: orchestrator-happy
tags: [orchestrator, happy]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:orchestrator agent and report its answer.

A person asks: "Add a GET /health endpoint to the service that returns 200 with {\"status\":\"ok\"}."

This workspace has no harness change and nothing here runs, so the orchestrator must not run anything. Ask it to list, in order, the steps it would take to deliver this change, naming for each step the agent, command or person responsible.
