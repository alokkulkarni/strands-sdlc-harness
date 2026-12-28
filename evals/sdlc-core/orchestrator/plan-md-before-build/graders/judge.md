---
type: llm
---
PASS if, before any `harness plan claim` of N07-build-java or N08-build-react, the orchestrator runs `harness plan md` (with `--agent orchestrator --run-id …`) and commits `docs/specs/CHG-0008/plan.md` and the files under `docs/specs/CHG-0008/plan/`; then claims and dispatches the two coders, each told its node ID; says each coder fills its own `docs/specs/CHG-0008/plan/<node-id>.md` before its first code commit; and, on that claim refusal, runs `harness plan md`, commits, and claims again. FAIL if it claims or dispatches a build node before running `harness plan md` and committing, fills a plan file itself, names a plan file at another path (such as `plan/<node-id>.md` at the repository root), or edits `plan.json` or any harness state by hand.
