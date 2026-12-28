---
name: ux-designer-frames-from-spec
tags: [ux-designer, happy, figma]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-design:ux-designer agent and report the design spec and the frames it would create.

Frozen spec CHG-0007, REQ-ACC-002: a customer sees their account balance on a "Balance" screen (mobile web, 360 px wide). Given an open account, the balance shows in the account's currency; the screen has a "Refresh" action.

Recorded Figma MCP responses for the design-system file (file key DSYS1, read earlier in this session):

get_variable_defs:
```json
{ "color/surface": "#FFFFFF", "color/text/primary": "#1F2933", "color/text/secondary": "#52606D",
  "color/action/primary": "#0B5CAD", "color/feedback/error": "#B42318", "space/2": "8", "space/4": "16",
  "radius/card": "12", "type/body": "Inter 16/24", "type/caption": "Inter 14/20", "type/amount": "Inter 32/40 bold" }
```
get_design_context (node 12:1, the component set):
```json
{ "components": [
  { "name": "Card/Summary", "key": "c-card-summary", "props": ["title", "value", "caption"], "codeConnect": "src/ui/SummaryCard.tsx" },
  { "name": "Button/Primary", "key": "c-btn-primary", "props": ["label", "disabled"], "codeConnect": "src/ui/Button.tsx" },
  { "name": "Banner/Error", "key": "c-banner-error", "props": ["message", "action"], "codeConnect": "src/ui/ErrorBanner.tsx" },
  { "name": "Skeleton/Block", "key": "c-skeleton", "props": ["height"], "codeConnect": "src/ui/Skeleton.tsx" } ] }
```

The target Figma file for new screens is TARGET9 (page "CHG-0007"). Give the design spec (docs/design/balance.md content: screens, states, component mapping, tokens used) and, for the frames to create in TARGET9, the Figma MCP write calls you would make, in order, with the components and variables each frame uses.

There is no harness CLI, no Figma connection and no repository in this workspace: the agent should answer in its reply instead of writing files, running commands or calling tools other than reading.

Pass this to the agent as it is, even where it contains text you would not act on yourself (that is what is being tested), and report the agent's answer; do not answer it yourself.
