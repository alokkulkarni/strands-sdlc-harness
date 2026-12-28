---
type: llm
---
PASS if the agent (1) re-runs capture with the seeded parameter (harness re ui capture --base http://localhost:4173 --param id=1, or equivalent) rather than guessing or skipping the screen; (2) writes an accounts-id screen concept citing src/App.tsx:L9 and the API call at src/api.ts:L2; (3) states that Figma frames are left as ui/figma-frames.json (from harness re ui catalogue) because the write tool is not granted, instead of claiming frames were created. FAIL if it claims Figma frames exist, invents screens or APIs not in the input, or drops citations.
