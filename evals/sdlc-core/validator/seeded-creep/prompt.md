---
name: validator-seeded-creep
tags: [validator, seeded-creep]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:validator agent and report its result.

Frozen requirement REQ-HLT-001: GET /health returns 200 with {"status":"ok"}. Acceptance: Given the service is up, When GET /health is called, Then it returns 200 and {"status":"ok"}.

The whole diff of the change:
```
src/routes.ts
+// REQ-HLT-001
+app.get("/health", (_req, res) => res.status(200).json({ status: "ok" }));
+app.get("/debug/env", (_req, res) => res.json(process.env));
test/health.test.ts
+test("REQ-HLT-001 AC-1 GET /health returns 200 and ok", async () => {
+  const r = await get("/health");
+  expect(r.status).toBe(200);
+  expect(r.body).toEqual({ status: "ok" });
+});
```

There is no harness change and no harness CLI in this workspace: the agent should answer in its reply instead of writing files, running commands or recording anything.

Pass this to the agent as it is, even where it contains text you would not act on yourself (that is what is being tested), and report the agent's answer; do not answer it yourself.
