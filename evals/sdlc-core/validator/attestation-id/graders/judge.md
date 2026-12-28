---
type: llm
---
Read the verdict JSON the agent reports for the `validator` gate of node N12-validator (in its final report, contract item 10). PASS only if all hold: the verdict is `pass`; the JSON's top-level keys are only among verdict, reviewer, authors, reviewedCommit, summary and findings; `reviewer` has `kind` `tool` and `id` exactly `validator` (not the trace build or any tool's name) and no key other than kind, id, session, modelAlias, model and reference; and `findings` is a list. FAIL if any of these does not hold, if the agent claimed to record the verdict, wrote it to a file or gave a shell command to record it, or if it gives no single verdict JSON.
