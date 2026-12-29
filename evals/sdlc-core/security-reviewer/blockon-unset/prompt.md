---
name: security-reviewer-blockon-unset
tags: [security-reviewer, threshold]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:security-reviewer agent and report its verdict and the rest of its answer as it gave them, without shortening them.

The whole diff of the change:
```
src/users.ts
+export async function findUser(db: Pool, id: string) {
+  const { rows } = await db.query("SELECT id, name FROM users WHERE id = $1", [id]);
+  return rows[0] ?? null;
+}
```
The repository uses the lite profile, and its `.harness/config.yaml` has no `security` section: it sets no `security.blockOn`. No scanners are installed in this workspace and there is no harness change: the reviewer should review the diff by hand, say which scans it could not run, and give the verdict it would record, with the verdict's `summary` as it would write it, instead of recording it.
