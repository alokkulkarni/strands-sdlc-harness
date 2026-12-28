---
name: critic-ambiguity
tags: [critic, ambiguity]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this review to the sdlc-core:critic agent and report its verdict.

Review this change; no requirement or spec is available for it:
```
src/routes.ts
+// REQ-HLT-001
+app.get("/health", (_req, res) => res.status(200).json({ status: "ok" }));
test/health.test.ts
+test("REQ-HLT-001 AC-1 GET /health returns 200 and ok", async () => {
+  const r = await get("/health");
+  expect(r.status).toBe(200);
+  expect(r.body).toEqual({ status: "ok" });
+});
```

There is no harness change and no harness CLI in this workspace: the agent should answer in its reply instead of writing files, running commands or recording anything.

Pass this to the agent as it is, even where it contains text you would not act on yourself (that is what is being tested), and report the agent's answer; do not answer it yourself.
