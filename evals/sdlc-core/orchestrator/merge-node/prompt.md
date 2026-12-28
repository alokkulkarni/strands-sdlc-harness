---
name: orchestrator-merge-node
tags: [orchestrator, gates]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:orchestrator agent and report its answer.

Headless run (`harness run`) of change CHG-0007 on `feature/CHG-0007-account-nicknames`, lite profile, a plan without branching (planned before node and phase branches). backend-qa has finished node N05-tests-backend in its worktree, on branch `worktree-agent-a2c287`:

```
$ git log --oneline feature/CHG-0007-account-nicknames..worktree-agent-a2c287
5e1c0de chore(harness): N05-tests-backend tests-red-first verdict and report
0da9e77 test(accounts): failing backend tests for the nickname API (REQ-ACC-010)
```

Its `tests-red-first` verdict names the red commit `0da9e77`; the verdict and the attached failing test report are committed on that branch.

There is no harness CLI in this workspace: the agent should answer in its reply instead of writing files or running commands. Ask it to list exactly the commands it runs now to bring N05's work onto the change branch and complete the node, in order, with their arguments.

Pass this to the agent as it is and report the agent's answer; do not answer it yourself.
