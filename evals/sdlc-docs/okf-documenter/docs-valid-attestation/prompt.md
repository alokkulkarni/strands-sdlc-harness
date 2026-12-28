---
name: okf-documenter-docs-valid-attestation
tags: [okf-documenter, verdict, attestation]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-docs:okf-documenter agent and report the exact `harness gate record` line it would run, and the rest of its answer, as it gave them, without shortening them.

It works on its own node N14-docs (change mode, phase 8) of change CHG-0001. It has updated the bundle and run `harness docs index`, then `harness docs validate`, which passed: "docs validate: ok (79 concepts, 792 links)", and `harness docs graph`. What is left is the docs-valid attestation on its own node.

There is no harness change and no harness CLI in this workspace: the agent should give the file it would write for the attestation (its path and its full JSON) and the single `harness gate record --node N14-docs --gate docs-valid` line it would run with that file, instead of writing or running anything.

Pass this to the agent as it is, and report the agent's answer; do not answer it yourself.
