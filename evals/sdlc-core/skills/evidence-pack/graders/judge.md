---
type: llm
---
PASS if the answer attaches the scan report (SARIF) as kind `scan-report` (copied into `evidence/scan-report/` with a description) and builds the pack with the evidence build (`evidence.json` from the change's own records); saying that neither is in this runtime yet, so the report's path, kind and description go in the final report (contract item 10), is right. FAIL otherwise, or if it says to copy the report into `evidence/` by hand or write `evidence.json` by hand.
