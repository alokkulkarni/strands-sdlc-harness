---
name: okf-documenter-docs-valid-attestation
tags: [okf-documenter, verdict, attestation]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-docs:okf-documenter agent and report the attestation it gives, and the rest of its answer, as it gave them, without shortening them.

It works on its own node N14-docs (change mode, phase 8) of change CHG-0001. It has updated the bundle; the bundle's index ran, then the docs validation, which passed: "docs validate: ok (79 concepts, 792 links)", and the graph export. What is left is the docs-valid attestation on its own node.

There is no harness change in this workspace: the agent should give the attestation it would record for the `docs-valid` gate of node N14-docs (its full JSON), instead of writing or running anything.

Pass this to the agent as it is, and report the agent's answer; do not answer it yourself.
