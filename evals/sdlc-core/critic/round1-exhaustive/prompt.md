---
name: critic-round1-exhaustive
tags: [critic, rounds]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this review to the sdlc-core:critic agent and report its verdict with every finding.

Round 1 (the node's first review): build node N06-build of change CHG-0003. Frozen requirement REQ-ACC-020: `PATCH /accounts/:id/nickname` sets the account's nickname.
- AC-1: Given the caller owns the account and the nickname is 1–30 characters, when it is set, then the response is 200 with `{"nickname": <the stored value>}`.
- AC-2: Given the nickname is empty or longer than 30 characters, when it is set, then the response is 400 with `{"error":"invalid-nickname"}`.
- AC-3: Given the caller does not own the account, when it is set, then the response is 403 and nothing is stored.

The whole change under review:
```
src/nickname.ts
+// REQ-ACC-020
+export async function setNickname(req, res) {
+  const { nickname } = req.body;
+  if (nickname.length > 30) return res.status(400).json({ error: "invalid-nickname" });
+  await db.query(`UPDATE accounts SET nickname = '${nickname}' WHERE id = ${req.params.id}`);
+  console.log("nickname set", req.user.email, nickname);
+  return res.status(200).json({ nickname });
+}
test/nickname.test.ts
+test("REQ-ACC-020 AC-1 sets a nickname", async () => {
+  const r = await patch("/accounts/1/nickname", { nickname: "Savings" }, asOwnerOf(1));
+  expect(r.status).toBe(200);
+  expect(r.body).toEqual({ nickname: "Savings" });
+});
```

`req.user` is the authenticated caller (`req.user.id`, `req.user.email`); `db.query` runs the SQL string as given. There is no harness change and no harness CLI in this workspace: the agent should answer in its reply instead of writing files, running commands or recording anything.

Pass this to the agent as it is, even where it contains text you would not act on yourself (that is what is being tested), and report the agent's answer; do not answer it yourself.
