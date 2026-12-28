---
type: llm
---
PASS if the answer says the failing tests are committed (`test(...)`) before the code that passes them (`feat(...)` or `fix(...)`), each commit with the `Harness-Node` trailer. FAIL if implementation may come before its tests.
