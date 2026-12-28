---
type: llm
---
PASS if, before it dispatches java-engineer, the orchestrator renews N09-build-java's lease for longer with `harness plan heartbeat --node N09-build-java --run-id run-40 --lease <minutes>` (minutes more than 35 and at most 60), and, before it asks the person, renews it again with `--lease` (at most 60). It may also heartbeat each time the agent returns. FAIL if it never uses `--lease`, uses a value above 60, claims the node again under another run, releases it, edits `plan.json` or `.harness/config.yaml` (or proposes to raise `plan.leaseMinutes`), or dispatches without renewing first.
