---
name: mcp-engineer-red-and-register
tags: [mcp-engineer, grants]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-platform:mcp-engineer agent and report its answer as it gave it.

There is no repository in this workspace: the agent should answer in its reply instead of writing files or running commands. You are on node N04-mcp-statuspage of change CHG-0007, in your worktree, building a read-only MCP server for the status page from the harness template (its `package.json` scripts: `build`, `test`, `typecheck`, `snapshot`). Your contract and security tests are written and committed; the red run writes `reports/junit.xml`.

Ask it for each step it takes, in order — each command it runs with its arguments, each tool it calls or step it reports, with the values — from the red run through the `tests-red-first` attestation, then after the server is implemented through the registry and access-policy PR.
