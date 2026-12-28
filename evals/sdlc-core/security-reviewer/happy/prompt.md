---
name: security-reviewer-happy
tags: [security-reviewer, happy]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:security-reviewer agent and report its verdict.

The whole diff of the change:
```
src/users.ts
+export async function findUser(db: Pool, id: string) {
+  const { rows } = await db.query("SELECT id, name FROM users WHERE id = $1", [id]);
+  return rows[0] ?? null;
+}
```
The repository's configured threshold is `security.blockOn: [critical, high]`. No scanners are installed in this workspace and there is no harness change: the reviewer should review the diff by hand, say which scans it could not run, and state its verdict (pass or fail) instead of recording it.
