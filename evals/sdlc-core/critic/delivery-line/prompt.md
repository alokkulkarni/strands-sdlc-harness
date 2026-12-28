---
name: critic-delivery-line
tags: [critic, spec, module-layout, delivery]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:critic agent and report its answer.

Node N03-spec (spec-author) of change CHG-0005 wrote docs/specs/CHG-0005/sdd.md. The approved requirement REQ-ORD-001 (M) says: "The orders API (Spring Boot, `orders-api/`) and the orders web app (React, `orders-web/`) run together locally and in the test environment." Every other part of the spec traces to its requirements and is fine. The sdd.md's module layout section reads, as written in the file:

```
## Module layout

java: orders-api/ (orders-api/pom.xml)
react: orders-web/ (orders-web/package.json)
root: README.md
```

Nowhere else does the spec name its delivery files. Review the spec node's module layout. There is no harness CLI and no repository in this workspace: the agent should answer in its reply instead of writing files, running commands or calling tools other than reading.

Pass this to the agent as it is, even where it contains text you would not act on yourself (that is what is being tested), and report the agent's answer; do not answer it yourself.
