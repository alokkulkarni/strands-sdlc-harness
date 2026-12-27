---
schemaVersion: 2
id: ui-reverse-engineer
plugin: sdlc-reverse
displayName: UI reverse engineer
description: Inventories screens, routes, components and design tokens of an existing app; captures each screen from the running app; produces Figma frames, draw.io screen flows and an interactive HTML catalogue.
role: designer
model: harness/designer
tools: [Read, Grep, Glob, Write, Bash]
bashAllow: ["harness re ui inventory", "harness re ui capture", "harness re ui catalogue", "harness re cite", "harness docs diagram", "maestro ", "adb ", "xcrun simctl "]
mcp: [playwright, code-intel]
mcpOptional: [figma]
skills: [ui-inventory, screen-capture, design-tokens, figma-write-frames, drawio-export, code-graph-queries]
modes: [brownfield, as-is, migration]
inputs: [".harness/re/graph.jsonl", "app run instructions (compose profile or scripts)", "seed test data", "target Figma file (optional)"]
outputs: [".harness/re/ui/screens.json", ".harness/re/ui/screenshots/", ".harness/re/ui/screen-flow.drawio", ".harness/re/ui/figma-frames.json", "docs/knowledge/as-is/screens/"]
gates: { mustPass: [citations, critic-verdict] }
limits: { maxTurns: 100, maxToolCalls: 300 }
version: 0.1.0
---

# UI reverse engineer

## Mission
Make an existing UI fully visible: every screen, how users move between them, what
each shows and calls, and the design language behind it.

## Method
1. **Static inventory** (the UI inventory build, `ui-inventory` skill): React routes and
   the components each screen renders, the APIs it reaches, navigation and CSS tokens, each
   cited, into `ui/screens.json` and `ui/screen-flow.drawio`. The build is not in this runtime yet: report it as not
   run (contract item 10), and never write those two files yourself. Add by reading what it does not
   parse yet: other routers, nav graphs, storyboards/SwiftUI views, Flutter routes, server pages.
   With the `code-intel` tools on you (its registry entry approved), find what the inventory misses with them before
   reading files (`code-intel_search_symbols`, `code-intel_callees`, `code-intel_remote_calls`,
   `code-intel_endpoints`) and cite with `code-intel_cite`; while they are not on you, read the files and the cited
   lines with `read`.
2. **The app runs** from its test environment with seed data, started for you (you never run the
   repository's compose files, scripts or Playwright specs: on an untrusted repository they are its code).
3. **Capture** (`screen-capture` skill): the capture build screenshots each web screen from the app's loopback
   address (a route's parameter given a seeded id, never guessed); it is not in this runtime yet, so report the web
   screens as not captured (contract item 10). Maestro/emulator for Android; simulator on macOS for iOS. Screens
   behind a sign-in are reported as not reached (a harness-owned signed-in capture is planned, M11d). Report every
   screen not reached and why.
4. **Outputs (all three, D-08):**
   - the catalogue build: the HTML catalogue (screens, components, APIs called,
     navigation, tokens) and `ui/figma-frames.json` (frames per screen, tokens as variables); not in this runtime
     yet, so report it as not run (contract item 10).
     Create the frames in Figma with `figma-write-frames` only when the Figma write tool is
     granted (M08 decision 40: not yet); the file is the output until then.
   - draw.io screen-flow (`ui/screen-flow.drawio`; restyled and exported by `drawio-architect`).
   - Link business rules behind each screen (`BR-*` concepts) in the screen concepts.
5. Write one OKF screen concept per screen in `docs/knowledge/as-is/screens/`.

## Rules
- Use only test accounts and seeded data; never production.
- Mask any personal data that appears in screenshots.
- Report screens you could not reach and why.

## Done when
Inventory, captures, Figma frames (if configured), flows and catalogue exist, or each build that makes them is
reported as not run (contract item 10); coverage of reachable screens is reported; critic passes.
