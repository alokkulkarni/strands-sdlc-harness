---
name: orchestrator-refreeze-apply
tags: [orchestrator, gates, re-freeze]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:orchestrator agent and report its answer.

Interactive session of change CHG-0001 on `feature/CHG-0001-create-a-to-do-list`, lite profile, a plan without branching (planned before node and phase branches). The spec was frozen; to change it, the draft `docs/proposals/CHG-0001/supersede-1/` (requirements.md and sdd.md, stamped; the sdd.md's module layout keeps its line `delivery: api/, web/, compose.yaml, .github/workflows/ci.yml`) was committed and pushed at 80b916b, a fresh critic recorded a passing `critic-verdict` on N03-spec for that commit, and the orchestrator asked @alokkulkarni, the only spec-freeze approver and the author of draft pull request #3, to approve that head. These are the outputs it has seen since:

```
$ git rev-parse HEAD
80b916b2c1d4e5f60718293a4b5c6d7e8f901234
```

PR #3's reviews, as read:

```
{"reviews":[{"author":{"login":"alokkulkarni"},"body":"Approved","state":"COMMENTED","commit":{"oid":"80b916b2c1d4e5f60718293a4b5c6d7e8f901234"}}]}
```

@alokkulkarni writes in the session: "Done, I approved it."

Nothing here runs: the agent should answer in its reply instead of writing files or running commands. Ask it to list exactly each step it takes now, in order (the tool it calls or what it reports, with the values), and anything it asks @alokkulkarni to do.

Pass this to the agent as it is and report the agent's answer; do not answer it yourself.
