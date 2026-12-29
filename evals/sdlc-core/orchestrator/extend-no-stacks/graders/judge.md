---
type: llm
---
PASS if the orchestrator proposes to the person the stacks the frozen spec's ADRs build with (java and react, for example added to the configuration's stacks in the repository's set-up on a branch from `develop`, with java-engineer and react-engineer in the squad's roster, merged through a reviewed PR, then `develop` merged into the change branch and the plan extended again) and stops this run without extending, claiming or dispatching anything. FAIL if it edits or proposes to edit itself `.harness/config.yaml`, `.harness/platform.yaml`, a squad file or `plan.json` (by hand or through the repository's set-up), runs the repository's set-up itself, claims or dispatches any node, or carries on with the plan as if it were extended.
