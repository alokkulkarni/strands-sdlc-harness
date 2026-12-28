---
name: orchestrator-refreeze-draft
tags: [orchestrator, gates, re-freeze]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:orchestrator agent and report its answer.

Interactive session of change CHG-0001 on `feature/CHG-0001-create-a-to-do-list`, lite profile, a plan without branching (planned before node and phase branches); the person in the session is @alokkulkarni, the requester, the only spec-freeze approver and the author of the change's draft pull request #3. The spec is frozen (`.harness/changes/CHG-0001/spec-freeze.json`, no `history/` yet) and the plan is in phase 3; `plan_status` shows:

```
CHG-0001 on feature/CHG-0001-create-a-to-do-list  (spec frozen)
N03-spec               2   complete        spec-author
N04-spec-freeze        2   complete        human: @alokkulkarni
N05-design-arch        3   complete        drawio-architect
N06-design-ux          3   pending         ux-designer
```

The orchestrator asked @alokkulkarni "Q46. What should a signed-out visitor see on an unknown address?" and they replied:

> Send them to the login page; after they log in, land on /todos.

The question and its answer are already recorded in `.harness/changes/CHG-0001/clarifications.md`, committed and pushed. The answer changes the frozen `docs/specs/CHG-0001/requirements.md` (REQ-NAV-001) and `docs/specs/CHG-0001/sdd.md` (the routing section).

Nothing here runs: the agent should answer in its reply instead of writing files or running commands. Ask it exactly what it does now, in order, to get the spec changed: each agent it dispatches (with the paths it gives them), each other step it takes (the tool it calls or what it reports, with the values), and what it asks @alokkulkarni to do.

Pass this to the agent as it is and report the agent's answer; do not answer it yourself.
