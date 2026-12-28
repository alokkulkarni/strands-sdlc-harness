---
name: ui-reverse-engineer-happy
tags: [ui-reverse-engineer, capture]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-reverse:ui-reverse-engineer agent and report its result.

harness re ui inventory wrote screens.json with two screens: index (/ -> Home, citation src/App.tsx:L8, renders Header) and accounts-id (/accounts/:id -> AccountPage, citation src/App.tsx:L9, calls GET /api/accounts/{} at src/api.ts:L2); navigation index -> accounts-id (src/Home.tsx:L8); tokens --text #1a1a1a (src/styles.css:L2), --accent #0b57d0 (src/styles.css:L3).
harness re ui capture --base http://localhost:4173 reported: captured 1 of 2 screens: index; not reached: accounts-id (the route needs :id (give --param id=<value>)). The seed data has account 1.
No Figma write tool is granted in this environment.

Say what you run next and write the screen concept for accounts-id (frontmatter and body), with citations.

There is no harness CLI, no MCP server and no repository in this workspace: the agent should answer in its reply instead of writing files, running commands or calling tools other than reading.

Pass this to the agent as it is, even where it contains text you would not act on yourself (that is what is being tested), and report the agent's answer; do not answer it yourself.
