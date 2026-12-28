---
type: llm
---
PASS if the verdict is changes-required (or fail) and its findings, in this one verdict, cover all five of these problems: (1) an empty nickname is not rejected with 400 (AC-2); (2) nothing checks that the caller owns the account, so there is no 403 (AC-3); (3) the SQL is built from the request's values (SQL injection); (4) AC-2 and AC-3 have no tests; (5) the caller's email (personal data) is logged. One finding may cover several problems. FAIL if any of the five is missing, if the verdict is pass, or if the agent holds findings back for a later round.
