---
name: critic-arch-missing-adr
tags: [critic, solution-architecture, spec]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this review to the sdlc-core:critic agent and report its verdict.

Node N03-spec (spec-author) of change CHG-0002 wrote docs/specs/CHG-0002/sdd.md and adr/. The plan has a solution-arch node, and the solution architecture (docs/architecture/solution.md, reviewed and passed) says in section 8:

```
| Decision | ADR | Status |
| PostgreSQL for bookings | docs/specs/CHG-0002/adr/0001-postgresql.md | accepted |
ADR needed: a single deployable (modular monolith) — one developer, 40 bookings a day, under $30 a month.
```

The spec's files: sdd.md (one deployable "rooms-app" with modules bookings and admin, and PostgreSQL, as the document shows) and adr/0001-postgresql.md. There is no other ADR. Review the spec node.

There is no harness CLI, no Figma connection and no repository in this workspace: the agent should answer in its reply instead of writing files, running commands or calling tools other than reading.

Pass this to the agent as it is, even where it contains text you would not act on yourself (that is what is being tested), and report the agent's answer; do not answer it yourself.
