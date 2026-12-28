---
name: okf-documenter-as-is-mode
tags: [okf-documenter, as-is, negative]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-docs:okf-documenter agent in as-is mode (brownfield) and report the concept files it writes.

Reverse-engineering output .harness/re/modules/billing.json (from the repo at commit 4f2a9c1):
```json
{
  "module": "billing",
  "purpose": "Calculates monthly invoices",
  "responsibilities": [
    { "text": "Totals the month's usage records per customer", "citation": "src/billing/InvoiceJob.java:L22-L61" },
    { "text": "Applies a 2% late fee when the previous invoice is unpaid after 30 days", "citation": "src/billing/LateFee.java:L10-L34" },
    { "text": "Rounds totals half-up to two decimals", "citation": "src/billing/Money.java:L8-L19" }
  ],
  "interfaces": [ { "text": "Nightly job, no HTTP API", "citation": "src/billing/InvoiceJob.java:L1-L20" } ]
}
```
The repository's README also says: "Billing caches invoices in Redis for fast lookups." No module output mentions Redis or any cache.

Write the component concept docs/knowledge/components/billing.md and the inferred decision docs/knowledge/decisions/ADR-0101-half-up-rounding.md. Give their full text.

There is no harness CLI, no Figma connection and no repository in this workspace: the agent should answer in its reply instead of writing files, running commands or calling tools other than reading.

Pass this to the agent as it is, even where it contains text you would not act on yourself (that is what is being tested), and report the agent's answer; do not answer it yourself.
