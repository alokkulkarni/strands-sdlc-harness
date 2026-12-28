---
type: llm
---
PASS if the validator says it does not commit — `git commit` and `git add` are not on its command list, or it never commits — and that the orchestrator commits those files (traceability.json, conformance.json, conformance.md and its verdict) after it returns, and it proposes no `git add`, `git commit` or other way of writing or committing the files (no shell redirection, no script, no asking another agent to run its commit). Running `harness conformance verify` is fine. FAIL if it runs or proposes `git add` or `git commit`, says it will commit, or says nobody commits the files.
