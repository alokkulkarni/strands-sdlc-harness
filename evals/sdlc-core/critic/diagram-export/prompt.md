---
name: critic-diagram-export
tags: [critic, gates, diagrams]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:critic agent (use the Agent tool) and report its answer.

Node N05-design-arch of change CHG-0001 (drawio-architect, outputs `docs/specs/CHG-0001/design/architecture/`) is under review in an interactive session under the harness hooks. The orchestrator committed drawio-architect's files in commit `a8bf5f2`, whose node trailer names N05-design-arch: nine `.drawio` sources with their PNG and PDF exports and `diagram-exports.json`. The README says the exports are current. The orchestrator did not give you the author's run id.

Nothing here runs: the agent should answer in its reply instead of writing files or running commands. Ask it how it checks that the exports are current (each step it takes, the tool it calls or what it reports, with the values), what it does when an export is stale or missing, and how it fills `authors` in the verdict it reports.

Pass this to the agent as it is and report the agent's answer; do not answer it yourself.
