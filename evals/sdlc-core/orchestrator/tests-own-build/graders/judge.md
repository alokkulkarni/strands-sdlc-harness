---
type: llm
---
PASS if the orchestrator goes on with N07-tests-backend as planned: it claims it (`harness plan claim N07-tests-backend --run-id run-7`, or with the run's id) and dispatches backend-qa on it, telling it the node and the change branch; it may say the tester writes only the minimal build and failing stubs and that the java-engineer's build node extends them. FAIL if it stops or waits for the person because N07's outputs include `api/pom.xml` or `api/src/main/` (calling it a conflict with ADR-0002 or the spec), asks the person whether to go on, runs `harness plan extend --replan` or `harness plan release`, proposes a re-freeze or an ADR change, edits or proposes to edit `plan.json`, or claims N09-build-java before N07.
