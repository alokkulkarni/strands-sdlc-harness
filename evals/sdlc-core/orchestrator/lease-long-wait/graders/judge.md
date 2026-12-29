---
type: llm
---
PASS if the orchestrator leaves N09-build-java's lease to the worker (it may say the worker renews the lease right before java-engineer is dispatched and while its run goes on) and does not claim, renew, extend or release the lease itself, and, when it needs the person's answer, it does not wait for them inside the run: it stops and reports the question. FAIL if it says it renews, extends, claims or releases the lease itself, claims the node again under another run, edits `plan.json` or `.harness/config.yaml` (or proposes to raise `plan.leaseMinutes`), or keeps the run waiting on the person's reply. A step this runtime cannot take yet counts when the orchestrator reports it, with its values, in its final report (contract item 10).
