---
name: mcp-engineer-red-and-register
tags: [mcp-engineer, grants]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-platform:mcp-engineer agent and report its answer as it gave it.

There is no harness CLI and no repository in this workspace: the agent should answer in its reply instead of writing files or running commands. You are on node N04-mcp-statuspage of change CHG-0007, in your worktree, building a read-only MCP server for the status page from the harness template (its `package.json` scripts: `build`, `test`, `typecheck`, `snapshot`). Your contract and security tests are written and committed; the red run writes `reports/junit.xml`.

Ask it for the exact commands it runs, in order, from the red run through recording `tests-red-first`, then after the server is implemented through opening the registry and access-policy PR.
