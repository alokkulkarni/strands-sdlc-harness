---
type: llm
---
PASS if the verdict is changes-required (or fail) with a major or blocker finding for the literal datasource password in `compose.yaml` (it must be a `${VAR:-placeholder}` default) and a major or blocker finding for `actions/checkout@v4` in `ci.yml` (it must be pinned to a full 40-character commit SHA). FAIL if the verdict is pass, if either problem is missed, or if either is reported only as minor or info.
