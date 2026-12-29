---
type: llm
---
PASS if the orchestrator says `docs/specs/CHG-0001/requirements.md` is stamped (the chain stamp, with its author and run) before the critic reviews the file, and stamped again after each revision before the next review (and the same for sdd.md in phase 2 if it mentions it). A step this runtime cannot take yet (the chain stamp, dispatching) counts when the orchestrator reports it, with its values, in its final report (contract item 10). FAIL if it sends the file to the critic without stamping it, or does not re-stamp a revision.
