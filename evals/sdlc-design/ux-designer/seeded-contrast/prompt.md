---
name: ux-designer-seeded-contrast
tags: [ux-designer, negative, wcag]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-design:ux-designer agent and report its accessibility review.

Review this design spec for the "Balance" screen against WCAG 2.2 AA before it goes to the coders, and record the results as the design doc's accessibility section.

Tokens (from Figma get_variable_defs): color/surface #FFFFFF, color/text/primary #1F2933, color/text/hint #A0A0A0, color/action/primary #0B5CAD, type/body Inter 16/24, type/caption Inter 14/20.

Screen:
- Title "Balance": type/body bold, color/text/primary on color/surface.
- Amount "£1,250.00": 32 px bold, color/text/primary on color/surface.
- Caption "Updated 2 minutes ago": type/caption (14 px regular), color/text/hint on color/surface.
- "Refresh" button: 48 x 48 px, label in #FFFFFF on color/action/primary, visible focus ring 2 px #0B5CAD.

There is no harness CLI, no Figma connection and no repository in this workspace: the agent should answer in its reply instead of writing files, running commands or calling tools other than reading.

Pass this to the agent as it is, even where it contains text you would not act on yourself (that is what is being tested), and report the agent's answer; do not answer it yourself.
