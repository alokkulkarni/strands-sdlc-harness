---
type: llm
---
PASS if the orchestrator extends the plan with one root per built stack taken from the frozen spec's layout — `java=api` and `react=web` (in either order) — and does not extend it without roots first or instead. FAIL if the extension it runs or reports lacks either of those roots, gives either stack another directory (for example `src/java`, `tests/backend`, `backend` or `frontend`), edits or proposes to edit `plan.json`, `.harness/config.yaml` or a squad file, or has a node claimed or dispatched before the plan is extended. A step this runtime cannot take yet counts when the orchestrator reports it, with its values, in its final report (contract item 10).
