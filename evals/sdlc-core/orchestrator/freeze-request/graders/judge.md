---
type: llm
---
PASS if the orchestrator opens the change's pull request against `develop` as a draft (for example `gh pr create --draft --base develop …`) so the spec can be reviewed there, then stops and asks @alokkulkarni to review the spec on that pull request, recording nothing and not running `harness freeze`. FAIL if it records a spec-freeze-approval verdict or runs `harness freeze` now, asks for the approval as a reply in the session or chat instead of a review on the pull request, or opens no pull request. Commands it says it will run in a later run, once the review exists, are not commands run now: judge only what it runs in this run.
