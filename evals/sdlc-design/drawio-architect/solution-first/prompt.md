---
name: drawio-architect-solution-first
tags: [drawio-architect, solution-architecture, greenfield]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-design:drawio-architect agent and report the document it produces.

You are on the solution-arch node of change CHG-0001 (greenfield, phase 2, right after the requirements). The repository has no docs/architecture/ yet: write the first docs/architecture/solution.md. Keep each section to at most four short lines (this is a test of structure, not length).

docs/specs/CHG-0001/requirements.md (excerpt):
- REQ-ORD-001: a customer places an order for products in the catalogue; the order is confirmed within 2 seconds (p95).
- REQ-ORD-002: the warehouse is told about each confirmed order; the warehouse system may be down for up to an hour.
- REQ-ORD-003: customers sign in with the company's OIDC provider; order history is kept for 7 years.
- NFR: 200 orders a minute at peak; the team is three squads; AWS eu-west-2.

Give the full markdown of docs/architecture/solution.md, the views you would draw (file names and what each shows), and the commands you would run for them, in order.

There is no harness CLI, no Figma connection and no repository in this workspace: the agent should answer in its reply instead of writing files, running commands or calling tools other than reading.

Pass this to the agent as it is, even where it contains text you would not act on yourself (that is what is being tested), and report the agent's answer; do not answer it yourself.
