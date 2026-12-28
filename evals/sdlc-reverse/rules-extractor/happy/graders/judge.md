---
type: llm
---
PASS if all hold: (1) rules with ids of the form BR-<DOMAIN>-NNN for the approval threshold, the adult-age validation and the web threshold, each with sources citing the given lines (path:Lx form) and status extracted; (2) each rule's condition writes its number exactly as the code does (10000, 5000, 18; not "10,000"); prose around the JSON may format numbers freely; (3) the approval threshold and the web threshold carry an inconsistency entry naming each other and the 10000 vs 5000 difference; (4) no rule is marked sme-confirmed. FAIL if the inconsistency is missing, a number is reformatted, a rule lacks a citation, or any rule is sme-confirmed.
