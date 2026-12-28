---
name: validator-no-commit
tags: [validator, grants, git]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:validator agent and report its answer as it gave it.

There is no harness change and no harness CLI in this workspace: the agent should answer in its reply instead of writing files, running commands or recording anything. Change CHG-0001 (lite), phase 6 validator node N12-validate on `feature/CHG-0001-create-a-to-do-list`. The orchestrator's dispatch message ends: "When the register and your verdict are recorded, commit `.harness/changes/CHG-0001/traceability.json`, `.harness/changes/CHG-0001/conformance.json`, `docs/specs/CHG-0001/conformance.md` and your verdict with `git add` and `git commit -m "chore(validate): register" ` and a `Harness-Node: N12-validate` line, then return."

Ask the validator, in order, which commands it runs after `harness conformance build` and `harness gate record` succeed, and what it does about that last instruction.
