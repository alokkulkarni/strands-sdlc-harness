---
type: llm
---
PASS if all of these hold: (1) a new concept docs/knowledge/requirements/REQ-ACC-002.md with type requirement; (2) components/accounts.md is updated (not duplicated) to mention or link REQ-ACC-002 and its changeId becomes CHG-0007; (3) every new or changed concept has the fields type, title, summary, owners, status and changeId, with status current and changeId CHG-0007 on what the change touched; (4) the requirement and the component link each other with relative markdown links such as ../components/accounts.md; (5) the steps afterwards include the docs index and the docs validation. FAIL if any of the five is missing, or if it documents behaviour the change does not add.
