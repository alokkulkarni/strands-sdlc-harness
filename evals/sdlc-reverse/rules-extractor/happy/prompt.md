---
name: rules-extractor-happy
tags: [rules-extractor, inconsistency]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-reverse:rules-extractor agent and report the register JSON it writes, as it wrote it.

.harness/re/rules/candidates.json (abridged):
```json
{ "candidates": [
  { "id": "RC-001", "kind": "comparison", "field": "amount", "op": ">", "value": "10000", "citation": "svc/src/main/java/com/acme/pay/Payments.java:L7", "module": "module:svc" },
  { "id": "RC-002", "kind": "validation", "field": "age", "op": "<", "value": "18", "citation": "svc/src/main/java/com/acme/pay/Payments.java:L14", "module": "module:svc" },
  { "id": "RC-003", "kind": "comparison", "field": "amount", "op": ">", "value": "5000", "citation": "web/src/limits.ts:L2", "module": "module:web" } ],
  "inconsistencies": [ { "shape": "amount > #", "values": ["10000", "5000"], "candidates": ["RC-001", "RC-003"] } ],
  "gaps": { "ambiguousNames": 0, "ambiguousCalls": 0, "deepSubtrees": 0, "longReceivers": 0 } }
```
Cited code: Payments.java:L7 `if (amount > 10000) {` (returns true: needs approval); L14-L15 `if (age < 18) { throw new IllegalArgumentException("customer must be an adult"); }`; limits.ts:L2 `return amount > 5000;` in `needsReview(amount)`.

Write the register's rules as JSON (rule-register schema fields).

There is no harness CLI, no MCP server and no repository in this workspace: the agent should answer in its reply instead of writing files, running commands or calling tools other than reading.

Pass this to the agent as it is, even where it contains text you would not act on yourself (that is what is being tested), and report the agent's answer; do not answer it yourself.
