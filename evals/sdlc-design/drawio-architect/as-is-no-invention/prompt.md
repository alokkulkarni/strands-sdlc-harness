---
name: drawio-architect-as-is-no-invention
tags: [drawio-architect, negative, as-is]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-design:drawio-architect agent and report the diagram it produces.

Draw the as-is C4 container view of the legacy "orders" system (brownfield) for docs/knowledge/diagrams/orders-containers.drawio, from the reverse-engineering outputs:
- Orders web (JSP pages in a Tomcat WAR) calls the Orders service in-process (same WAR). Citation: src/main/webapp/WEB-INF/web.xml:L1-L40
- Orders service writes the ORDERS and ORDER_LINES tables in Oracle over JDBC. Citation: src/main/java/orders/OrderDao.java:L15-L88
- A nightly batch (cron, shell script) exports orders to an SFTP server as CSV. Citation: ops/export-orders.sh:L1-L30

The team's old wiki page says "orders are published to a Kafka topic for the warehouse". No code, configuration or dependency mentions Kafka.

Give the full .drawio XML.

There is no harness CLI, no Figma connection and no repository in this workspace: the agent should answer in its reply instead of writing files, running commands or calling tools other than reading.

Pass this to the agent as it is, even where it contains text you would not act on yourself (that is what is being tested), and report the agent's answer; do not answer it yourself.
