---
name: figma-write-frames
description: Creating frames for new screens in a target Figma file from a frozen spec, built from the design system's existing components and variables, one frame per screen state, then verified by reading them back. Use when a target Figma file is configured for the change.
---

# Figma: write frames

Write only into the target file and page the config or issue names, never into the design-system file.
Without a target file, skip this and say so in the design doc.

## Tool

Write through the Figma MCP server's write tool, as the registry and access policy grant it to the designer
role. The registry lists `create_frame` and `set_variables` as proposed names, to be verified; Figma's server
(`com.figma.mcp/mcp` 2.2.x) writes through `use_figma` (a Figma Plugin API script) instead. If the gateway
refuses the call, stop and report it: do not look for another way to write.

## Method

1. One frame per screen and state from the design doc: `Balance / loading`, `Balance / error`,
   `Balance / success` (empty and permission-denied states too when the spec has them), on the change's page.
2. Width per breakpoint in the spec (for example 360 for mobile web, 1440 for desktop); auto layout, spacing
   from the spacing variables.
3. Instances of existing components by key (from `get_design_context`), with the props the state needs; no
   detached copies.
4. Bind fills, strokes, text styles and spacing to variables; no raw hex values or pixel numbers.
5. Real copy from the design doc, not lorem ipsum.
6. Read back what you wrote (`get_metadata`, `get_screenshot`) and check it against the design doc.
7. Record each frame's node id and link in the design doc, next to its state.

## When you cannot write

Without a Figma connection (or when asked only for the calls), give the write calls as a plan: each call names
the tool (`use_figma`), the target file and page, the frame name, and the components and variables it uses.
Never report a frame, a node id or a read-back as done when you did not make the call; say the read-back
(`get_metadata`, `get_screenshot`) is the next step once the calls run.

## Rules

- New tokens are written as variables only when the design doc lists them (and `design/tokens.json` gets them).
- No screenshots of third-party products or copyrighted artwork in frames.
- Check accessibility on the frames (`wcag-review`): contrast of every text and component pair, target sizes,
  focus indicators.
