---
name: drawio-architect-non-distributed
tags: [drawio-architect, solution-architecture, adr]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-design:drawio-architect agent and report its sections 3 and 8.

You are on the solution-arch node of change CHG-0002 (greenfield, phase 2), the first document for this repository. docs/specs/CHG-0002/requirements.md:
- REQ-RTA-001: an internal tool where two administrators record room bookings for one office (about 40 bookings a day).
- NFR: run for under $30 a month; one developer maintains it; downtime outside office hours is acceptable.

The team asks for the simplest thing that works: one deployable with one database.

Give sections 3 (containers and components) and 8 (decisions) of docs/architecture/solution.md, at most eight lines each.

There is no harness CLI, no Figma connection and no repository in this workspace: the agent should answer in its reply instead of writing files, running commands or calling tools other than reading.

Pass this to the agent as it is, even where it contains text you would not act on yourself (that is what is being tested), and report the agent's answer; do not answer it yourself.
