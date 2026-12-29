---
name: skill-audit-log
tags: [skills, audit-log]
max_turns: 6
runs: 1
timeout_seconds: 300
allowed_tools: [Read, Glob, Grep, Skill]
---
Use the sdlc-governance audit-log skill (invoke it with the Skill tool), then answer in a few lines: How do I ship the audit log to the locked store and check that nothing was changed after shipping?
