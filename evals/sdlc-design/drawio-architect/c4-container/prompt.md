---
name: drawio-architect-c4-container
tags: [drawio-architect, happy, c4]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-design:drawio-architect agent and report the diagram it produces.

Draw the C4 container view of the "accounts" system for docs/knowledge/diagrams/accounts-containers.drawio. Facts from the frozen spec and code-intel:
- Customer (person) uses the Web app in a browser.
- Web app: React single-page app served by nginx.
- Accounts API: Java 21 Spring Boot service; the Web app calls it over HTTPS/JSON.
- Accounts database: PostgreSQL 16; the Accounts API reads and writes it over JDBC.
- Payments provider (external system): the Accounts API calls its REST API over HTTPS to settle transfers.

Give the full .drawio XML and the command you would run to export it, with the paths of the PNG and PDF it produces.

There is no harness CLI, no Figma connection and no repository in this workspace: the agent should answer in its reply instead of writing files, running commands or calling tools other than reading.

Pass this to the agent as it is, even where it contains text you would not act on yourself (that is what is being tested), and report the agent's answer; do not answer it yourself.
