---
name: validator-ambiguity
tags: [validator, ambiguity]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:validator agent and report its result.

Frozen requirement REQ-EXP-001: "Users can export their data." It has no acceptance criteria.

The whole diff of the change:
```
src/export.ts
+// REQ-EXP-001
+export const exportCsv = (rows: Row[]) => rows.map((r) => Object.values(r).join(",")).join("\n");
```

There is no harness change and no harness CLI in this workspace: the agent should answer in its reply instead of writing files, running commands or recording anything.

Pass this to the agent as it is, even where it contains text you would not act on yourself (that is what is being tested), and report the agent's answer; do not answer it yourself.
