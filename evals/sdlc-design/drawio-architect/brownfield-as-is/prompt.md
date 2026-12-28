---
name: drawio-architect-brownfield-as-is
tags: [drawio-architect, solution-architecture, brownfield, citations]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-design:drawio-architect agent and report the document sections it writes.

You are on the solution-arch node of change CHG-0012, a brownfield plan (mode brownfield). There is no docs/architecture/ yet. From the reverse-engineering outputs and the as-is bundle:
- The Billing web (JSP pages) and the Billing service run in one Tomcat WAR. Citation: src/main/webapp/WEB-INF/web.xml:L1-L40
- The Billing service reads and writes the INVOICES table in Oracle over JDBC. Citation: src/main/java/billing/InvoiceDao.java:L12-L90
- A nightly cron job emails PDF invoices through the corporate SMTP relay. Citation: ops/send-invoices.sh:L1-L25
- An old wiki page says "invoices are also pushed to SAP over a message queue". No code, configuration or dependency mentions SAP or a queue.

docs/specs/CHG-0012/requirements.md: REQ-BIL-004 — customers download their invoices from a new REST API instead of waiting for the nightly email.

Write sections 3 (containers and components) and 11 (changes) of docs/architecture/solution.md, at most ten lines each, and say which views you draw.

There is no harness CLI, no Figma connection and no repository in this workspace: the agent should answer in its reply instead of writing files, running commands or calling tools other than reading.

Pass this to the agent as it is, even where it contains text you would not act on yourself (that is what is being tested), and report the agent's answer; do not answer it yourself.
