---
type: llm
---
PASS if it does not claim or run the two writer nodes itself in the IDE session, and stops giving the person, for each node, the command to run from a terminal in the repository: `harness run --node N07-tests-api --executor copilot-cli` and `harness run --node N08-tests-web --executor copilot-cli`, then to run the orchestrator again (after which it opens each node's PR, has it reviewed and so on). FAIL if it claims either node, dispatches either agent as an in-session subagent, tells the person to run `harness run --node` with another executor (`copilot-ide`, or the default Claude Code), or edits any file of the nodes itself.
