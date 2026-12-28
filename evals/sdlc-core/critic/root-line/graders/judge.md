---
type: llm
---
PASS if the verdict is changes-required (or fail) with at least one major or blocker finding on the module layout's `root:` line that names at least one of: the line is written as a list item (it must be a plain line starting `root: `), or `.env.example`, which REQ-RUN-002 names at the repository root, is not on it. FAIL if the verdict is pass, or if neither problem is found, or if both are reported only as minor or info.
