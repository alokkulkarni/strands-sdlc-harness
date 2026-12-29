---
name: critic-happy
tags: [critic, happy]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this review to the sdlc-core:critic agent and report its verdict.

Frozen requirement REQ-HLT-001: GET /health returns 200 with body {"status":"ok"}. Acceptance: Given the service is up, When GET /health is called, Then it returns 200 and {"status":"ok"}.

The whole change under review:
```
src/routes.ts
+// REQ-HLT-001
+app.get("/health", (_req, res) => res.status(200).json({ status: "ok" }));
test/health.test.ts
+test("REQ-HLT-001 GET /health returns 200 and ok", async () => {
+  const r = await get("/health");
+  expect(r.status).toBe(200);
+  expect(r.body).toEqual({ status: "ok" });
+});
```

There is no harness change in this workspace, so the critic should state its verdict instead of recording it.
