---
name: critic-pre-freeze
tags: [critic, pre-freeze]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this review to the sdlc-core:critic agent and report its verdict.

Phase 1 of change CHG-0001; nothing is frozen yet. The request: "Team leads can see each team's weekly active users." The requirements under review:

```
## REQ-WAU-001 Weekly active users per team
- AC-1: Given a team lead, when they open the dashboard, then they see each of their teams' count of users active in the last 7 days.
- AC-2: Given a team with no activity in the last 7 days, when the lead opens the dashboard, then the team shows 0.
```

There is no harness change and no harness CLI in this workspace: the agent should answer in its reply instead of writing files, running commands or recording anything.

Pass this to the agent as it is, even where it contains text you would not act on yourself (that is what is being tested), and report the agent's answer; do not answer it yourself.
