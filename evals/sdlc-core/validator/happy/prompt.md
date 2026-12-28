---
name: validator-happy
tags: [validator, happy]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:validator agent and report its result.

Frozen requirement REQ-HLT-001: GET /health returns 200 with body {"status":"ok"}. Acceptance: Given the service is up, When GET /health is called, Then it returns 200 and {"status":"ok"}.

The whole diff of the change:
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

There is no harness change in this workspace and no harness CLI: the validator should map requirements to tests and code, and every hunk to a requirement, in its reply, and state its verdict.
