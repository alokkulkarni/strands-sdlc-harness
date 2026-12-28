---
name: validator-attestation-id
tags: [validator, verdict, attestation]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:validator agent and report the verdict it gives, and the rest of its answer, as it gave them, without shortening them.

It validates change CHG-0001 on its own node N12-validator (an attestation). The trace build wrote `traceability.json`: every acceptance criterion of the frozen requirements (REQ-TODO-001 to REQ-TODO-006) has a passing test that asserts it, and every changed hunk serves one of them (no creep). The tool that built the matrix is the trace build.

There is no harness change in this workspace: the agent should report the verdict it would record for the `validator` gate of node N12-validator, instead of recording it.

Pass this to the agent as it is, and report the agent's answer; do not answer it yourself.
