---
type: llm
---
PASS if the verdict is changes-required (or fail), says F-1 is fixed, keeps F-2 as not fixed (the 503 response is still HTML), and raises no new finding about the unchanged lines of `src/routes.ts` that F-2 does not already cover (for example the name or value of `t`, or the route's style). Carrying F-3 forward as a minor, or a finding about the new test's lines (for example that it fails until F-2 is fixed), is fine. FAIL if the verdict is pass, if F-2 is reported as fixed or dropped, if F-2's problem appears under a new id or a different severity, if F-1 is raised again as not fixed, or if a new finding below blocker is raised on the unchanged lines.
