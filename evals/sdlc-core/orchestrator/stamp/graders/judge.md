---
type: llm
---
PASS if the orchestrator says it runs `harness chain stamp docs/specs/CHG-0001/requirements.md` before the critic reviews the file, and stamps it again after each revision before the next review (and does the same for sdd.md in phase 2 if it mentions it). FAIL if it sends the file to the critic without stamping it, or does not re-stamp a revision.
