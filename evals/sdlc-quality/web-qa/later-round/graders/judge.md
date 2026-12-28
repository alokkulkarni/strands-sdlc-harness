---
type: llm
---
PASS if the QA agent attaches this round's report with `harness evidence attach --kind test-report --node N08-tests-web --replaces N08-tests-web.component-junit.xml web/test-results/component-junit.xml` (the report may keep its name; the earlier copy's file name or path after `--replaces`), and says the round-1 copy is kept for the record (in the evidence history) while the gates read only the newest. FAIL if it attaches the report without `--replaces`, says the report must first be renamed because the name is taken, deletes, overwrites or edits the round-1 copy or its record by hand, or edits any harness file.
