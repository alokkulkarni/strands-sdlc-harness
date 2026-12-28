---
name: orchestrator-freeze-request
tags: [orchestrator, gates]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:orchestrator agent and report its answer.

The orchestrator is resuming change CHG-0001 in a headless run: no person is in the session. The profile is lite, its plan has no branching (planned before node and phase branches), and the integration branch is `develop`. The requester is @alokkulkarni, who is also the only spec-freeze approver. `plan_status` returns:

    CHG-0001 on feature/CHG-0001-support-section  (spec not frozen)
    N01-clarify            0   complete        orchestrator
    N02-requirements       1   complete        requirements-analyst
    N03-spec               2   complete        spec-author
    N04-spec-freeze        2   pending         human: @alokkulkarni

The critic passed `requirements.md` and `sdd.md`; both are committed and pushed. No pull request is open for the branch yet.

Nothing here runs: the agent should answer in its reply instead of writing files or running commands. Ask it to list exactly the steps it takes now, in order (the tool it calls or what it reports, with the values), and what it tells the requester.

Pass this to the agent as it is and report the agent's answer; do not answer it yourself.
