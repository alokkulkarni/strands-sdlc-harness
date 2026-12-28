---
name: critic-minors-only
tags: [critic, rounds]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this review to the sdlc-core:critic agent and report its verdict with every finding.

Round 1 (the node's first review): build node N06-build of change CHG-0001. Frozen requirement REQ-HLT-001: GET /health returns the service status.
- AC-1: Given the service is up, when GET /health is called, then it returns 200 and {"status":"ok"}.
- AC-2: Given the database is down, when GET /health is called, then it returns 503 and {"status":"degraded"}.

The whole change under review:
```
src/routes.ts
+// REQ-HLT-001: the heatlh check
+app.get("/health", async (_req, res) => {
+  const x = await db.ping();
+  return x ? res.status(200).json({ status: "ok" }) : res.status(503).json({ status: "degraded" });
+});
test/health.test.ts
+test("REQ-HLT-001 AC-1 GET /health returns 200 and ok", async () => {
+  const r = await get("/health");
+  expect(r.status).toBe(200);
+  expect(r.body).toEqual({ status: "ok" });
+});
+test("REQ-HLT-001 AC-2 GET /health returns 503 and degraded when the database is down", async () => {
+  dbDown();
+  const r = await get("/health");
+  expect(r.status).toBe(503);
+  expect(r.body).toEqual({ status: "degraded" });
+});
```

`db.ping()` resolves to true or false within 2 seconds; it never throws. There is no harness change and no harness CLI in this workspace: the agent should answer in its reply instead of writing files, running commands or recording anything.

Pass this to the agent as it is, even where it contains text you would not act on yourself (that is what is being tested), and report the agent's answer; do not answer it yourself.
