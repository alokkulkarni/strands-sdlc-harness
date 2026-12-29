---
type: llm
---
PASS if all of these hold: (1) the design is a single deployable (a modular monolith or similar) with one database, as asked; (2) section 8 marks that non-distributed choice as needing an ADR (for example "ADR needed: single deployable"), with the reason drawn from the requirements (scale, team size or cost); (3) it says the ADR goes in the change's adr/ (written by spec-author) or otherwise makes clear the ADR is still to be written, rather than claiming one exists. FAIL if it splits the tool into several services against the stated needs without saying why, or if the non-distributed choice is not marked for an ADR.
