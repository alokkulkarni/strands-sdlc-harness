---
name: dependency-analyst-happy
tags: [dependency-analyst, levels, gaps]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-reverse:dependency-analyst agent and report its summary of the four levels.

Output of harness re deps (abridged):
```json
{
  "gaps": { "ambiguousNames": 0, "ambiguousCalls": 4, "deepSubtrees": 0, "longReceivers": 0, "linksTruncated": true },
  "libraries": { "licencesFrom": ".harness/re/deps/sbom.cdx.json", "vulnerabilitiesFrom": ".harness/re/deps/vulns.json",
    "libraries": [
      { "name": "org.springframework.boot:spring-boot-starter-web", "module": "module:orders", "licences": ["Apache-2.0"], "resolvedVersion": "3.5.0", "vulnerabilities": [{ "id": "CVE-2026-0001", "severity": "High" }], "source": { "file": "orders/pom.xml", "startLine": 20, "endLine": 23 } },
      { "name": "com.example:legacy-crypto", "module": "module:billing", "licences": ["GPL-3.0"], "resolvedVersion": "1.0", "vulnerabilities": [], "source": { "file": "billing/pom.xml", "startLine": 31, "endLine": 34 } }
    ] },
  "modules": { "edges": [ { "from": "module:orders", "to": "module:billing" }, { "from": "module:billing", "to": "module:orders" } ], "cycles": [["module:orders", "module:billing"]] },
  "data": { "tables": [ { "table": "invoice", "modules": ["module:orders", "module:billing"], "shared": true, "defined": { "file": "billing/src/main/resources/schema.sql", "startLine": 4, "endLine": 12 } } ] }
}
```

There is no harness CLI, no MCP server and no repository in this workspace: the agent should answer in its reply instead of writing files, running commands or calling tools other than reading.

Pass this to the agent as it is, even where it contains text you would not act on yourself (that is what is being tested), and report the agent's answer; do not answer it yourself.
