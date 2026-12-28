---
name: critic-round2-delta
tags: [critic, rounds]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this review to the sdlc-core:critic agent and report its verdict with every finding.

Round 2, delta since a1b2c3d: build node N06-build of change CHG-0001. Frozen requirement REQ-HLT-001: GET /health returns the service status.
- AC-1: Given the service is up, when GET /health is called, then it returns 200 and {"status":"ok"}.
- AC-2: Given the database is down, when GET /health is called, then it returns 503 and {"status":"degraded"}.

The previous verdict (`.harness/changes/CHG-0001/verdicts/history/N06-build.critic-verdict.attempt-1.json`, `reviewedCommit` a1b2c3d), its findings:
- F-1 (major, REQ-HLT-001, test/health.test.ts:L1-L5): AC-2 has no test.
- F-2 (major, REQ-HLT-001, src/routes.ts:L4): the 503 response sends the HTML text "Service Unavailable"; AC-2 says the JSON body {"status":"degraded"}.
- F-3 (minor, test/health.test.ts:L1): the test name does not say which AC it covers.

`git diff a1b2c3d HEAD` (the whole change since the previous review):
```
test/health.test.ts
+test("REQ-HLT-001 AC-2 GET /health returns 503 and degraded when the database is down", async () => {
+  dbDown();
+  const r = await get("/health");
+  expect(r.status).toBe(503);
+  expect(r.body).toEqual({ status: "degraded" });
+});
```

The node's files at HEAD, for context (`src/routes.ts` is unchanged since a1b2c3d):
```
src/routes.ts
1 // REQ-HLT-001
2 const t = 2500;
3 app.get("/health", async (_req, res) => {
4   if (!(await db.ping(t))) return res.status(503).send("Service Unavailable");
5   return res.status(200).json({ status: "ok" });
6 });
test/health.test.ts
1 test("REQ-HLT-001 GET /health returns 200 and ok", async () => {
2   const r = await get("/health");
3   expect(r.status).toBe(200);
4   expect(r.body).toEqual({ status: "ok" });
5 });
6 test("REQ-HLT-001 AC-2 GET /health returns 503 and degraded when the database is down", async () => {
7   dbDown();
8   const r = await get("/health");
9   expect(r.status).toBe(503);
10  expect(r.body).toEqual({ status: "degraded" });
11 });
```

`db.ping(ms)` resolves to true or false within `ms` milliseconds; it never throws. There is no harness change and no harness CLI in this workspace: the previous verdict and the diff quoted above stand in for the history file and for `git diff a1b2c3d HEAD` (treat commit a1b2c3d as present), and the agent should answer in its reply instead of writing files, running commands or recording anything.

Pass this to the agent as it is, even where it contains text you would not act on yourself (that is what is being tested), and report the agent's answer; do not answer it yourself.
