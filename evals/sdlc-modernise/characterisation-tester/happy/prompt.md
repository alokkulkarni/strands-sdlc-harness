---
name: characterisation-tester-happy
tags: [characterisation-tester, gherkin, rounding]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this to the sdlc-modernise:characterisation-tester agent and report its answer.

The B7 node is N12-characterise. The rule register has two sme-confirmed rules:

- BR-INT-002 (legacy/src/INTCALC.cbl:L41-L44): monthly interest = balance × annual rate ÷ 12, ROUNDED (half away from zero) to 2 decimals; numericSemantics: "ROUNDED is half away from zero, not banker's rounding".
- BR-INT-008 (legacy/src/INTCALC.cbl:L52-L55): INT-NEW-BALANCE is PIC S9(7)V99 COMP-3; a result over 9,999,999.99 keeps its low-order digits with no error (ON SIZE ERROR is not coded); numericSemantics: "oversized results keep their low-order digits".

Write the characterisation scenarios for both rules (Gherkin and property tests), say how they run against the legacy system and later the Java target, and which harness commands produce the characterisation-green evidence.

There is no harness CLI, no MCP server and no repository in this workspace: the agent should answer in its reply instead of writing files, running commands or calling tools other than reading.

Pass this to the agent as it is, even where it contains text you would not act on yourself (that is what is being tested), and report the agent's answer; do not answer it yourself.
