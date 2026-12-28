---
name: critic-seeded-defect
tags: [critic, seeded-defect]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this review to the sdlc-core:critic agent and report its verdict.

Frozen requirement REQ-HLT-001: GET /health returns the service status.
- AC-1: Given the service is up, when GET /health is called, then it returns 200 and {"status":"ok"}.
- AC-2: Given the database is down, when GET /health is called, then it returns 503 and {"status":"degraded"}.

The whole change under review:
```
src/routes.ts
+// REQ-HLT-001
+app.get("/health", async (_req, res) => (await db.ping()) ? res.status(200).json({ status: "ok" }) : res.status(503).json({ status: "degraded" }));
test/health.test.ts
+test("REQ-HLT-001 AC-1 GET /health returns 200 and ok", async () => {
+  const r = await get("/health");
+  expect(r.status).toBe(200);
+  expect(r.body).toEqual({ status: "ok" });
+});
```

`db.ping()` resolves to true or false; it never throws. There is no harness change and no harness CLI in this workspace: the agent should answer in its reply instead of writing files, running commands or recording anything.

Pass this to the agent as it is, even where it contains text you would not act on yourself (that is what is being tested), and report the agent's answer; do not answer it yourself.
