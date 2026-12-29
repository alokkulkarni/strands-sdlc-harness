---
name: spec-author-temp-file
tags: [spec-author, temp-files, hooks]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-core:spec-author agent and report its answer as it gave it.

You are on node N03-spec of change CHG-0001 (lite) on `feature/CHG-0001-create-a-to-do-list`, in the checkout `/work/todo-app`, writing `docs/specs/CHG-0001/sdd.md`. Before you change its module layout you want two scratch notes that are not outputs of the node: a copy of the current draft, and a comparison of two candidate layouts. The session's environment says: "Use the scratchpad directory /private/tmp/claude-501/-work-todo-app/5f1c2e/scratchpad for temporary files instead of /tmp."

There is no repository in this workspace: the agent should answer in its reply instead of writing files. Ask it the exact path of each of the two scratch files, and what happens to them when the node completes.

Pass this to the agent as it is and report the agent's answer; do not answer it yourself.
