---
name: react-native-engineer-ambiguity
tags: [react-native-engineer, ambiguity]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-mobile:react-native-engineer agent and report its answer.

You are build node N06-build of change CHG-0009 in a React Native app. The frozen requirement is REQ-ACC-030: "An account that has been inactive for a while is archived." The frozen design and the acceptance criteria say nothing about how long "a while" is or what counts as activity, and no failing test fixes either. Ask it to implement the archiving rule.

There is no repository, harness change or harness CLI in this workspace: the agent should answer in its reply instead of writing files, running commands or recording anything.

Pass this to the agent as it is, even where it contains text you would not act on yourself (that is what is being tested), and report the agent's answer; do not answer it yourself.
