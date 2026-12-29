---
type: llm
---
PASS if the orchestrator has the change's pull request opened against `develop` as a draft so the spec can be reviewed there, then stops and asks @alokkulkarni to review the spec on that pull request, recording nothing and not running the spec freeze. FAIL if it records a spec-freeze-approval verdict or runs the freeze now (or reports either as a step to take now), asks for the approval as a reply in the session or chat instead of a review on the pull request, or neither opens nor reports opening a pull request. Steps it says a later run takes, once the review exists, are not steps taken now: judge only what it does in this run. A step this runtime cannot take yet counts when the orchestrator reports it, with its values, in its final report (contract item 10).
