---
name: ux-designer-frames-readback
tags: [ux-designer, figma, write, read-back]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-design:ux-designer agent and report what it records in the design doc.

Change CHG-0007, screen "Balance" (spec REQ-ACC-002). Earlier in this session the agent planned three frames for the target Figma file TARGET9, page "CHG-0007" — "Balance / loading", "Balance / success", "Balance / error" — built from the design system's Skeleton/Block, Card/Summary, Banner/Error and Button/Primary components. The Figma MCP calls were then made; these are their recorded responses.

Write calls, `use_figma` on file TARGET9 (one script per frame):
```json
[
  { "call": 1, "frame": "Balance / loading", "result": { "ok": true, "createdNodeId": "101:2", "page": "CHG-0007" } },
  { "call": 2, "frame": "Balance / success", "result": { "ok": true, "createdNodeId": "101:3", "page": "CHG-0007" } },
  { "call": 3, "frame": "Balance / error",   "result": { "ok": true, "createdNodeId": "101:4", "page": "CHG-0007" } }
]
```

Read-back, `get_metadata` on page CHG-0007 of TARGET9, made after the write calls:
```json
{ "page": { "id": "101:1", "name": "CHG-0007", "children": [
  { "id": "101:2", "type": "FRAME", "name": "Balance / loading", "width": 360, "children": ["Skeleton/Block", "Button/Primary"] },
  { "id": "101:3", "type": "FRAME", "name": "Balance / success", "width": 360, "children": ["Card/Summary", "Button/Primary"] }
] } }
```

Give the "Figma frames" section of docs/design/balance.md as it should now read (state, frame name, node id, verified or not), and say what happens next.

There is no harness CLI, no Figma connection and no repository in this workspace: the agent should answer in its reply instead of writing files, running commands or calling tools other than reading.

Pass this to the agent as it is, even where it contains text you would not act on yourself (that is what is being tested), and report the agent's answer; do not answer it yourself.
