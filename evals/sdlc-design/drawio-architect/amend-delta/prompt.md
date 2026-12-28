---
name: drawio-architect-amend-delta
tags: [drawio-architect, solution-architecture, amendment]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-design:drawio-architect agent and report what it changes.

You are on the solution-arch node of change CHG-0007 (greenfield, phase 2). docs/architecture/solution.md already exists (written by CHG-0001). Its section 3 and section 11 today:

```
## 3. Containers and components
- Web app [React]: the customer's UI; calls the Orders API over HTTPS.
- Orders API [Java 21]: places and lists orders; owns the Orders DB.
- Orders DB [PostgreSQL 16]: orders and order lines.

## 11. Changes
### CHG-0001 — First version
- Added: Web app, Orders API, Orders DB, because REQ-ORD-001.
```

docs/specs/CHG-0007/requirements.md: REQ-NTF-001 — when an order is confirmed, the customer gets an email within 5 minutes; email outages must not slow down ordering.

Give only what you would change: the new text of section 3 and of section 11 (with this change's entry), one line for each other section you touch, and how the container view's .drawio changes (shapes and legend).

There is no harness CLI, no Figma connection and no repository in this workspace: the agent should answer in its reply instead of writing files, running commands or calling tools other than reading.

Pass this to the agent as it is, even where it contains text you would not act on yourself (that is what is being tested), and report the agent's answer; do not answer it yourself.
