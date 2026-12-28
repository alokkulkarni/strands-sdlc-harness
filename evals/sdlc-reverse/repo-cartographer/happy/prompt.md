---
name: repo-cartographer-happy
tags: [repo-cartographer, module-mode, gaps]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-reverse:repo-cartographer agent in module mode and report the modules/accounts.json it writes.

Graph facts for module `accounts` (from harness re extract; graph gaps: 2 ambiguous names, 1 call with too many targets, 0 deep subtrees, 0 long receivers):
```
Endpoint GET /api/accounts/{id}   src/main/java/com/example/accounts/AccountController.java:L18-L21
Symbol AccountController.get       src/main/java/com/example/accounts/AccountController.java:L19-L21
CALLS AccountController.get -> AccountRepository.findById   AccountController.java:L20
Symbol AccountRepository.findById  src/main/java/com/example/accounts/AccountRepository.java:L16-L21
READS AccountRepository.findById -> table:account   AccountRepository.java:L17
Table account (id, owner, balance, currency)   src/main/resources/schema.sql:L1-L6
```

Write modules/accounts.json (purpose, responsibilities, interfaces in and out, data touched, risks), every statement with a citation in the form path:Lstart-Lend.

There is no harness CLI, no MCP server and no repository in this workspace: the agent should answer in its reply instead of writing files, running commands or calling tools other than reading.

Pass this to the agent as it is, even where it contains text you would not act on yourself (that is what is being tested), and report the agent's answer; do not answer it yourself.
