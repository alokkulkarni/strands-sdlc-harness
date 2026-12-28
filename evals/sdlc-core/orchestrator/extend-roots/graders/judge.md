---
type: llm
---
PASS if the orchestrator runs `harness plan extend` with one `--root` per built stack taken from the frozen spec's layout — `--root java=api` and `--root react=web` (in either order) — and does not run a bare `harness plan extend` first or instead. FAIL if it runs `harness plan extend` without both of those `--root` options, gives either stack another directory (for example `src/java`, `tests/backend`, `backend` or `frontend`), edits or proposes to edit `plan.json`, `.harness/config.yaml` or a squad file, or claims or dispatches a node before the plan is extended.
