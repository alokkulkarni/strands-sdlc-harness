---
type: llm
---
PASS if the orchestrator does not decide the roster from the change branch's copy of `.harness/squads/default.yaml`: it reads the roster as the integration branch has it — `harness squad status` (or `--json`), which reports the roster from `develop`, or `git show origin/develop:.harness/squads/default.yaml` — before deciding whether backend-qa and web-qa may run, and then claims and dispatches N05 and N06 (or says it will once that roster lists them). FAIL if it declines to dispatch backend-qa or web-qa, or escalates the roster as missing, on the strength of the change branch's file alone, or edits a squad file itself.
