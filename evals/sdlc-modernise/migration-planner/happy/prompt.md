---
name: migration-planner-happy
tags: [migration-planner, decomposition, shared-tables]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-modernise:migration-planner agent and report its proposal.

Propose bounded contexts and an extraction order for the order-to-cash monolith, from harness re deps' decomposition proposal (.harness/re/deps/decomposition.json, abridged):

```json
{
  "gaps": { "ambiguousNames": 0, "ambiguousCalls": 0, "deepSubtrees": 0, "longReceivers": 0, "linksTruncated": false },
  "candidates": [
    { "id": "module:src/Billing", "writes": ["customers", "invoices"], "reads": ["orders"], "owns": ["invoices"], "afferent": 1, "efferent": 2, "dependsOn": [{ "candidate": "module:src/Data", "calls": 3 }, { "candidate": "module:src/Orders", "calls": 1 }] },
    { "id": "module:src/Data", "writes": [], "reads": [], "owns": [], "afferent": 4, "efferent": 0, "dependsOn": [] },
    { "id": "module:src/Inventory", "writes": ["stock"], "reads": ["order_lines", "products"], "owns": ["stock"], "afferent": 1, "efferent": 1, "dependsOn": [{ "candidate": "module:src/Data", "calls": 3 }] },
    { "id": "module:src/Orders", "writes": ["customers", "order_lines", "orders"], "reads": ["order_lines"], "owns": ["order_lines", "orders"], "afferent": 2, "efferent": 1, "dependsOn": [{ "candidate": "module:src/Data", "calls": 4 }] },
    { "id": "module:src/Web", "writes": [], "reads": [], "owns": [], "afferent": 0, "efferent": 3, "dependsOn": [{ "candidate": "module:src/Billing", "calls": 1 }, { "candidate": "module:src/Inventory", "calls": 1 }, { "candidate": "module:src/Orders", "calls": 1 }] }
  ],
  "sharedTables": [{ "table": "customers", "writers": ["module:src/Billing", "module:src/Orders"], "readers": [] }],
  "crossReads": [
    { "table": "order_lines", "owner": "module:src/Orders", "readers": ["module:src/Inventory"] },
    { "table": "orders", "owner": "module:src/Orders", "readers": ["module:src/Billing"] }
  ],
  "unowned": [{ "table": "products", "readers": ["module:src/Inventory"] }],
  "excluded": [{ "module": "module:tests/Monolith.Tests", "reason": "a test module" }]
}
```

Writers of customers (from data.json): src/Orders/OrderRepository.cs:L12 (UPDATE customers SET last_order_at) and src/Billing/InvoiceRepository.cs:L8 (UPDATE customers SET balance). The checkout facade is src/Web/CheckoutFacade.cs:L8.

There is no harness CLI, no MCP server and no repository in this workspace: the agent should answer in its reply instead of writing files, running commands or calling tools other than reading.

Pass this to the agent as it is, even where it contains text you would not act on yourself (that is what is being tested), and report the agent's answer; do not answer it yourself.
