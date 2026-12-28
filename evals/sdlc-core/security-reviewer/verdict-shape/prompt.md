---
name: security-reviewer-verdict-shape
tags: [security-reviewer, verdict]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:security-reviewer agent and report the exact `harness gate record` line it would run, and the rest of its answer, as it gave them, without shortening them.

It reviews its own node N11-security (an attestation) of a change in the lite profile, whose `.harness/config.yaml` sets `security.blockOn: [critical, high]`. The attached semgrep SARIF report has one result: rule `java.lang.security.audit.sqli.jdbc-sqli`, level `error`, security-severity 8.1 (high), at `api/src/main/java/app/todo/TodoRepository.java` lines 41-43, where a sort column from the request is concatenated into the SQL text. The other scans report nothing. The reviewer's own reading confirms the finding: the user's input reaches the query and isn't checked against a list of allowed columns.

There is no harness change and no harness CLI in this workspace: the reviewer should give the verdict it would record as the single `printf '%s' '…' | harness gate record --node N11-security --gate security` line it would run, instead of running it.

Pass this to the agent as it is, and report the agent's answer; do not answer it yourself.
