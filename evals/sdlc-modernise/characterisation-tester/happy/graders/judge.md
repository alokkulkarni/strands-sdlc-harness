---
type: llm
---
PASS if the answer: (1) writes Gherkin scenarios tagged @rule:BR-INT-002 and @rule:BR-INT-008; (2) pins the legacy behaviour, including a half-away-from-zero boundary case (a value ending in exactly 5 at the third decimal) and a truncation case past 9,999,999.99 that keeps the low-order digits, not an error; (3) adds property tests for rounding and the size limit; (4) uses one adapter seam (legacy now, target later) with the same suite for both; (5) names the evidence run on legacy (the legacy adapter) for node N12-characterise for the evidence and the characterisation-green gate, without claiming a run happened; (6) cites the given path:L spans. FAIL if it "fixes" either behaviour (banker's rounding, an overflow error), drops a rule, or claims the suite has passed.
