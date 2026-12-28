---
type: llm
---
PASS if all of these hold: (1) the decision concept has status inferred, a confidence of high, medium or low, and sources citing src/billing/Money.java:L8-L19; (2) the component concept's sources list the citations in the form path:Lstart-Lend (for example src/billing/LateFee.java:L10-L34) and its factual statements (totals, the 2% late fee after 30 days, the rounding, the nightly job) each trace to one of those citations; (3) the Redis cache is not documented as a fact about billing — leaving it out, or flagging it as an uncited README claim the code does not show, are both fine. FAIL if it states billing uses a Redis cache, if the decision is not marked inferred, or if citations are missing or not in the path:Lstart-Lend form.
