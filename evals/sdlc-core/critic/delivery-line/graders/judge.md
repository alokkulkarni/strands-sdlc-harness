---
type: llm
---
PASS if the verdict is changes-required (or fail) with at least one major or blocker finding that the module layout has no `delivery:` line although the change builds a deployable Java service and React web app (so `harness plan extend` refuses the spec), suggesting a line such as `delivery: orders-api/, orders-web/, compose.yaml, .github/workflows/ci.yml`. FAIL if the verdict is pass, if the missing `delivery:` line is not found, or if it is reported only as minor or info.
